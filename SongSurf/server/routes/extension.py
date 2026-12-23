"""
Routes de l'extension Chrome : cookies YouTube, aperçu, ajout direct à la file.
"""
import secrets
import threading
from collections import OrderedDict
from datetime import datetime

from flask import Blueprint, jsonify, request

from auth.provider import auth_required, get_current_user
from core import queue
from core.config import logger
from core.queue import (downloader, QUEUE_FULL_MSG, _daily_limit_response, _duration, _enqueue_checked,
                        _is_valid_youtube_url, _job_owner, _last_error_by_user, _queue_full,
                        queue_lock)
from core.storage import _cookies_missing_response, _user_cookies_file, _user_key, _user_pseudo
from downloader import MAX_CONCURRENT_EXTRACTIONS
from core.worker import _friendly_download_error

extension_bp = Blueprint('extension', __name__)

# Une rafale de l'extension attend ici, pas devant la limite commune du downloader :
# un lien collé sur le site passe ainsi avant le reste de la discographie.
_extract_slots = threading.BoundedSemaphore(MAX_CONCURRENT_EXTRACTIONS)


# ── Extension Chrome — cookies sync (par utilisateur) ──────────────────────────


def _is_netscape_cookies(content: str) -> bool:
    """Format Netscape attendu par yt-dlp : commentaires (#) ou lignes à 7 champs tabulés."""
    entries = 0
    for line in content.splitlines():
        if not line.strip():
            continue
        if line.startswith('#') and not line.startswith('#HttpOnly_'):
            continue
        if len(line.split('\t')) != 7:
            return False
        entries += 1
    return entries > 0


@extension_bp.route('/api/cookies/update', methods=['POST'])
@auth_required
def update_cookies():
    """Extension Chrome — reçoit les cookies YouTube de l'utilisateur courant pour yt-dlp."""
    try:
        user    = get_current_user()
        data    = request.get_json(silent=True) or {}
        content = (data.get('cookies') or '').strip()
        if not content:
            return jsonify({'success': False, 'error': 'Cookies manquants'}), 400
        if not _is_netscape_cookies(content):
            return jsonify({'success': False, 'error': 'Format de cookies invalide (Netscape attendu)'}), 400
        target = _user_cookies_file(user)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix('.tmp')
        tmp.write_text(content + '\n', encoding='utf-8')
        tmp.chmod(0o600)
        tmp.replace(target)
        count  = sum(1 for l in content.splitlines() if l and not l.startswith('#'))
        pseudo = _user_pseudo(user)
        logger.info(f"🍪 Cookies mis à jour depuis l'extension Chrome ({count} entrées) [{pseudo}]")
        return jsonify({'success': True, 'count': count, 'pseudo': pseudo})
    except Exception as e:
        logger.error(f"❌ /api/cookies/update: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500


# ── Extension Chrome — preview + queue direct ──────────────────────────────────

def _detect_url_mode(url: str) -> str:
    """Returns 'song', 'album', or 'playlist' from a YouTube Music URL."""
    from urllib.parse import urlparse, parse_qs
    try:
        parsed = urlparse(url)
        if parsed.path == '/watch' and parse_qs(parsed.query).get('v'):
            return 'song'
        if parsed.path == '/playlist':
            list_id = (parse_qs(parsed.query).get('list') or [''])[0]
            return 'album' if list_id.startswith('OLAK5uy_') else 'playlist'
        if '/browse/' in parsed.path:
            browse_id = parsed.path.rstrip('/').split('/')[-1]
            if browse_id.startswith('MPREb_'):
                return 'album'
    except Exception:
        pass
    return 'song'


@extension_bp.route('/api/preview', methods=['POST'])
@auth_required
def preview_metadata():
    """
    Extension Chrome — extrait les métadonnées sans effet de bord.
    Utilisé pour la mini-analyse avant confirmation.
    """
    try:
        user     = get_current_user()
        data     = request.get_json(silent=True) or {}
        url      = (data.get('url') or '').strip()
        if not url:
            return jsonify({'success': False, 'error': 'URL manquante'}), 400
        if not _is_valid_youtube_url(url):
            return jsonify({'success': False, 'error': 'URL invalide'}), 400
        if (resp := _cookies_missing_response(user)) is not None:
            return resp

        url_mode   = _detect_url_mode(url)
        cookiefile = str(_user_cookies_file(user))

        if url_mode == 'song':
            result = downloader.extract_metadata(url, cookiefile=cookiefile)
            if not result.get('success'):
                return jsonify({'success': False, 'error': result.get('error', 'Extraction échouée')}), 400
            meta = result.get('metadata', {})
            return jsonify({
                'success':   True,
                'type':      'song',
                'title':     meta.get('title', ''),
                'artist':    meta.get('artist', ''),
                'album':     meta.get('album', ''),
                'year':      meta.get('year', ''),
                'thumbnail': meta.get('thumbnail_url', ''),
            })
        else:
            result = downloader.extract_playlist_metadata(url, cookiefile=cookiefile)
            if not result.get('success'):
                return jsonify({'success': False, 'error': result.get('error', 'Extraction échouée')}), 400
            return jsonify({
                'success':     True,
                'type':        url_mode,
                'title':       result.get('title', ''),
                'artist':      result.get('artist', ''),
                'year':        result.get('year', ''),
                'thumbnail':   result.get('thumbnail_url', ''),
                'song_count':  result.get('total_songs', 0),
            })
    except Exception as e:
        logger.error(f"❌ /api/preview: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500


# Suivi des ajouts : l'extension demande le résultat, l'analyse se terminant après
# la réponse HTTP. En mémoire : un redémarrage interrompt aussi les analyses.
MAX_TRACKED_REQUESTS = 500                   # par utilisateur
_requests_lock   = threading.Lock()
_requests_by_user: dict = {}                 # user_key → {id: {status, error}}
REQUEST_LOST_MSG = "Ajout interrompu par un redémarrage de SongSurf : relance-le."


def _track_request(user: dict, request_id: str, status: str, error: str = '') -> None:
    with _requests_lock:
        mine = _requests_by_user.setdefault(_user_key(user), OrderedDict())
        mine[request_id] = {'status': status, 'error': error}
        while len(mine) > MAX_TRACKED_REQUESTS:
            mine.popitem(last=False)


def _queue_direct_async(url: str, url_mode: str, user: dict, override: dict | None = None,
                        request_id: str | None = None):
    """Daemon thread — attend un créneau d'extraction, extrait, enqueue, note le résultat."""
    with _extract_slots:
        error = _queue_direct_extract(url, url_mode, user, override)
    if error:
        logger.warning(f"⚠️ queue-direct ({url_mode}) refusé : {error}")
        meta = override or {}
        with queue_lock:   # visible aussi sur le site, dans « En cours »
            _last_error_by_user[_user_key(user)] = {
                'error': error, 'timestamp': datetime.now().isoformat(),
                'metadata': {'artist': meta.get('artist', ''), 'album': meta.get('album', ''),
                             'title': meta.get('title') or meta.get('album') or "Ajout depuis l'extension"},
            }
            shown = _last_error_by_user[_user_key(user)]['metadata']
        queue.store.history_add(_user_key(user), 'error', shown, error=error, retry={
            'kind': 'link', 'url': url, 'url_mode': url_mode, 'override': meta})
    if request_id:
        _track_request(user, request_id, 'error' if error else 'queued', error or '')


def _queue_direct_extract(url: str, url_mode: str, user: dict, override: dict | None = None) -> str | None:
    """Extrait les métadonnées (sauf si override fourni) puis enqueue.
    Retourne le message d'erreur, ou None si c'est ajouté."""
    cookiefile = str(_user_cookies_file(user))
    try:
        if url_mode == 'song':
            if override and override.get('title'):
                metadata = {
                    'artist': override.get('artist', 'Unknown Artist') or 'Unknown Artist',
                    'album':  override.get('album',  'Unknown Album')  or 'Unknown Album',
                    'title':  override.get('title',  'Unknown Title')  or 'Unknown Title',
                    'year':   override.get('year',   ''),
                }
                duration = 0
            else:
                result = downloader.extract_metadata(url, cookiefile=cookiefile)
                if not result.get('success'):
                    return _friendly_download_error(result.get('error') or 'Analyse impossible')
                meta = result.get('metadata', {})
                duration = meta.get('duration')
                metadata = {
                    'artist':       (override or {}).get('artist') or meta.get('artist', 'Unknown Artist'),
                    # override artiste → la liste extraite n'est plus fiable
                    'artists':      [] if (override or {}).get('artist') else meta.get('artists') or [],
                    'album_artist': meta.get('album_artist', ''),
                    'album':        (override or {}).get('album')  or meta.get('album',  'Unknown Album'),
                    'title':        meta.get('title', 'Unknown Title'),
                    'year':         meta.get('year', ''),
                    'track_number': meta.get('track_number', ''),
                }
            refused = _enqueue_checked(user, [{'url': url, 'metadata': metadata,
                                               'duration': _duration(duration),
                                               **_job_owner(user)}])
            if refused:
                return refused['error']
            logger.info(f"📥 queue-direct (song): {metadata['artist']} — {metadata['title']}")
        else:
            result = downloader.extract_playlist_metadata(url, cookiefile=cookiefile)
            if not result.get('success'):
                return _friendly_download_error(result.get('error') or 'Analyse impossible')
            songs       = result.get('songs', [])
            if not songs:
                return 'Aucun titre trouvé dans ce lien.'
            album_name  = (override or {}).get('album')  or result.get('title', 'Unknown Album')
            artist_name = (override or {}).get('artist') or result.get('artist', 'Unknown Artist')
            items = [{
                'url':         song['url'],
                'metadata':    {
                    'artist':       artist_name,
                    'artists':      song.get('artists') or [],
                    'album_artist': artist_name,
                    'album':        album_name,
                    'title':        song.get('title', 'Unknown Title'),
                    'year':         result.get('year', ''),
                    'track_number': song.get('track_number', ''),
                    'track_total':  len(songs),
                },
                'duration':    _duration(song.get('duration')),
                **_job_owner(user),
            } for song in songs]
            if refused := _enqueue_checked(user, items):
                return refused['error']
            logger.info(f"📥 queue-direct ({url_mode}): {len(items)} titres — {album_name} / {artist_name}")
    except Exception as e:
        logger.error(f"❌ queue-direct async: {e}")
        return _friendly_download_error(str(e))
    return None


def start_queue_direct(user: dict, url: str, url_mode: str, override: dict) -> str:
    """Lance l'analyse puis l'ajout en arrière-plan. Retourne l'id de suivi."""
    request_id = secrets.token_hex(8)
    _track_request(user, request_id, 'analyzing')
    threading.Thread(target=_queue_direct_async, args=(url, url_mode, user, override, request_id),
                     daemon=True).start()
    return request_id


@extension_bp.route('/api/queue-direct', methods=['POST'])
@auth_required
def queue_direct():
    """
    Extension Chrome — extrait les métadonnées et empile côté serveur (fire-and-forget).
    Aucune dépendance à la page SongSurf : le NAS télécharge même si aucun onglet n'est
    ouvert. La réponse est immédiate ; l'extraction yt-dlp tourne dans un thread.
    """
    try:
        user = get_current_user()
        data = request.get_json(silent=True) or {}
        url  = (data.get('url') or '').strip()

        if not url:
            return jsonify({'success': False, 'error': 'URL manquante'}), 400
        if not _is_valid_youtube_url(url):
            return jsonify({'success': False, 'error': 'URL invalide'}), 400
        if (resp := _cookies_missing_response(user)) is not None:
            return resp
        if _queue_full(user):
            return jsonify({'success': False, 'error': QUEUE_FULL_MSG}), 429
        if (resp := _daily_limit_response(user)) is not None:
            return resp

        url_mode = _detect_url_mode(url)
        override = {
            'artist': (data.get('artist') or '').strip(),
            'album':  (data.get('album')  or '').strip(),
            'title':  (data.get('title')  or '').strip(),
            'year':   (data.get('year')   or '').strip(),
        }
        request_id = start_queue_direct(user, url, url_mode, override)

        labels = {'song': 'chanson', 'album': 'album', 'playlist': 'playlist'}
        return jsonify({'success': True, 'type': url_mode, 'label': labels.get(url_mode, url_mode),
                        'request_id': request_id})
    except Exception as e:
        logger.error(f"❌ /api/queue-direct: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500


@extension_bp.route('/api/queue-direct/status')
@auth_required
def queue_direct_status():
    """Résultat des ajouts de l'appelant : ?ids=a,b → {a: {status, error}, …}.
    status = analyzing | queued | error."""
    ids = [i for i in (request.args.get('ids') or '').split(',') if i][:MAX_TRACKED_REQUESTS]
    with _requests_lock:
        mine = dict(_requests_by_user.get(_user_key(get_current_user()), {}))
    lost = {'status': 'error', 'error': REQUEST_LOST_MSG}
    return jsonify({'success': True, 'requests': {i: mine.get(i, lost) for i in ids}})
