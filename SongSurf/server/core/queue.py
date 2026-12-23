"""
File de téléchargement : état partagé, quota journalier, mise en file.
"""
import logging
import re
import threading
from datetime import datetime

from flask import jsonify

from downloader import YouTubeDownloader
from state_store import StateStore
from core import config
from core.fsfilter import PLAYLISTS_DIR
from core.storage import _user_key, _user_pseudo

logger = logging.getLogger('songsurf')

# ── URL validation ─────────────────────────────────────────────────────────────

_ALLOWED_YT_DOMAINS = ('youtube.com', 'music.youtube.com', 'm.youtube.com', 'youtu.be')


def _is_valid_youtube_url(url: str) -> bool:
    if not url or not isinstance(url, str):
        return False
    url = url.strip()
    if not url.startswith('https://'):
        return False
    try:
        from urllib.parse import urlparse
        netloc = urlparse(url).netloc.lower()
        host = netloc[4:] if netloc.startswith('www.') else netloc
    except Exception:
        return False
    if host not in _ALLOWED_YT_DOMAINS and netloc not in _ALLOWED_YT_DOMAINS:
        return False
    if re.search(r'[<>\'";{}\\`]', url):
        return False
    return True


def _video_id(url: str) -> str | None:
    """Identifiant de la vidéo (watch?v=, youtu.be/, /shorts/, /live/), sinon None."""
    m = re.search(r'(?:[?&]v=|youtu\.be/|/(?:shorts|live)/)([\w-]{11})(?![\w-])', url or '')
    return m.group(1) if m else None


# ── Downloader (global, uses config.TEMP_DIR for staging) ────────────────────────────

downloader = YouTubeDownloader(config.TEMP_DIR, config.BASE_MUSIC_DIR)

# ── Download queue (persistante, round-robin entre utilisateurs) ─────────────────
# La file vit dans SQLite (state_store) : un redémarrage en plein batch reprend là
# où il s'était arrêté. Un album = un job, un titre seul = un job d'une piste ; le
# worker prend les titres un par un, chaque utilisateur à tour de rôle, pour que
# deux membres en parallèle avancent tous les deux. Le serveur est propriétaire de
# la file : elle continue à se vider même si le navigateur quitte la page.
MAX_PENDING_JOBS = 100          # nombre max d'albums/titres en attente, par utilisateur
queue_lock  = threading.Lock()  # download_status + _last_*_by_user
_queue_wakeup = threading.Event()

store = StateStore(config.STATE_DIR / 'songsurf.db')

download_status = {
    'in_progress': False,
    'current_download': None,
    'progress': None,
    'queue_size': 0,
    'batch_active': False,
    'batch_total': 0,
    'batch_done': 0,
    'batch_percent': 0,
}

# Dernier succès / dernière erreur, rangés par clé utilisateur : /api/status ne renvoie
# que ceux de l'appelant (jamais le titre ou le chemin d'un autre membre). Sous queue_lock.
_last_completed_by_user = {}
_last_error_by_user     = {}

QUEUE_FULL_MSG = 'File pleine, réessaie dans un instant.'


# ── Daily download quota (par utilisateur, admin illimité) ─────────────────────

def _today() -> str:
    return datetime.now().date().isoformat()


def _daily_limit_for(user: dict) -> int:
    """Quota du jour de l'utilisateur ; 0 = illimité (admin, ou limite désactivée)."""
    if user.get('role') == 'admin':
        return 0
    return max(0, config.DAILY_DOWNLOAD_LIMIT)


def _daily_left(user: dict) -> int | None:
    """Titres que l'utilisateur peut encore ajouter aujourd'hui ; None = illimité.
    Ceux déjà dans la file comptent : sinon plusieurs albums ajoutés de suite
    passeraient tous avant le premier téléchargement terminé."""
    limit = _daily_limit_for(user)
    if not limit:
        return None
    key = _user_key(user)
    return max(0, limit - store.daily_count(key, _today()) - store.queued_songs(key))


def _quota_error(user: dict, wanted: int = 1) -> str | None:
    """Message de refus si `wanted` titres dépassent ce qui reste aujourd'hui."""
    left = _daily_left(user)
    if left is None or wanted <= left:
        return None
    limit = _daily_limit_for(user)
    if left == 0:
        return f'Limite journalière atteinte ({limit} titres par jour). Réessaie demain.'
    return (f"Trop de titres : {wanted} demandés, il t'en reste {left} aujourd'hui "
            f'(limite de {limit} par jour). Rien n\'a été ajouté.')


def _daily_limit_response(user: dict):
    """429 si le quota du jour est déjà épuisé, sinon None."""
    error = _quota_error(user)
    return (jsonify({'success': False, 'error': error, 'code': 'daily_limit'}), 429) if error else None


def _queue_full(user: dict) -> bool:
    return store.pending_jobs(_user_key(user)) >= MAX_PENDING_JOBS


def _start_or_extend_batch(added_count: int):
    if added_count <= 0:
        return
    with queue_lock:
        if not download_status.get('batch_active'):
            download_status['batch_active'] = True
            download_status['batch_total'] = 0
            download_status['batch_done'] = 0
            download_status['batch_percent'] = 0
        download_status['batch_total'] += added_count


def _job_owner(user: dict) -> dict:
    """Champs propriétaire recopiés dans chaque titre de la file."""
    return {
        'user_key':    _user_key(user),
        'user_pseudo': _user_pseudo(user),
        'user_role':   user.get('role', 'member'),
        'added_at':    datetime.now().isoformat(),
    }


def _duration(value) -> int:
    """Durée d'un titre en secondes (0 si inconnue) : sert à estimer son avancement."""
    try:
        return max(0, int(float(value or 0)))
    except (TypeError, ValueError):
        return 0


def _enqueue_job(user: dict, songs):
    """Empile un job (liste de titres) de `user` dans la file persistante.

    Sans contrôle : les routes passent par _enqueue_checked().
    """
    if not songs:
        return 0
    added = store.enqueue_job(_user_key(user), list(songs))
    _start_or_extend_batch(added)
    _queue_wakeup.set()
    return added


_enqueue_check_lock = threading.Lock()   # contrôle + ajout indissociables


def _enqueue_checked(user: dict, songs) -> dict | None:
    """Ajoute les titres si la file et le quota le permettent : tout ou rien.
    Retourne None si c'est ajouté, sinon le refus {success, error, code}."""
    with _enqueue_check_lock:
        if _queue_full(user):
            return {'success': False, 'error': QUEUE_FULL_MSG, 'code': 'queue_full'}
        if error := _quota_error(user, len(songs)):
            return {'success': False, 'error': error, 'code': 'daily_limit'}
        _enqueue_job(user, songs)
    return None


# Titre en cours à arrêter (id dans la file) : lu par le worker et par yt-dlp.
cancelled_ids: set = set()


def _cancel_job(user: dict, job_id: int) -> bool:
    """Arrête un ajout de l'utilisateur : titres en attente retirés, titre en cours
    interrompu. Les titres déjà téléchargés restent. False si l'ajout n'existe plus."""
    removed, active_id = store.cancel_job(_user_key(user), job_id)
    if active_id is not None:
        cancelled_ids.add(active_id)
    if removed:
        with queue_lock:
            done = int(download_status.get('batch_done', 0))
            download_status['batch_total'] = max(done, int(download_status.get('batch_total', 0)) - removed)
            if done >= download_status['batch_total'] and store.pending_count() == 0:
                download_status['batch_active'] = False
    return bool(removed) or active_id is not None


def _collection_items(user: dict, songs: list, title: str, artist: str = '', year: str = '',
                      playlist: bool = False) -> list:
    """Titres d'un album ou d'une playlist, prêts pour la file.
    Album : tous rangés chez `artist`. Playlist : un dossier à son nom, chaque titre
    garde son artiste, numérotés 1..N dans l'ordre de la playlist."""
    items = []
    for i, song in enumerate(songs, 1):
        own = song.get('artist') or 'Unknown Artist'
        items.append({
            'url':      song['url'],
            'metadata': {
                'artist':       own if playlist else artist or own,
                'artists':      song.get('artists') or [],
                'album_artist': PLAYLISTS_DIR if playlist else artist,
                'album':        title or 'Unknown Album',
                'title':        song.get('title') or 'Unknown Title',
                'year':         '' if playlist else year,
                'track_number': i if playlist else song.get('track_number', ''),
                'track_total':  len(songs),
                **({'playlist': True} if playlist else {}),
            },
            'duration': _duration(song.get('duration')),
            **_job_owner(user),
        })
    return items
