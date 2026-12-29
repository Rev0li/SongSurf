#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
downloader.py - Module de téléchargement avec yt-dlp

FONCTIONNALITÉ:
  - Télécharge les vidéos YouTube en MP3 via yt-dlp
  - Gestion de la progression en temps réel
  - Conversion automatique en MP3 (via FFmpeg)
  - Gestion des erreurs robuste
"""

import yt_dlp
from pathlib import Path
import os
import re
import shutil
import threading
import unicodedata
from datetime import datetime
import logging

logger = logging.getLogger('songsurf')

# « (Official Music Video) », « [Official Audio] », « (Official Video Remastered) »
_VIDEO_MENTION = re.compile(r'\s*[(\[]\s*official\b[^)\]]*\b(?:video|audio|visuali[sz]er)\b[^)\]]*[)\]]', re.IGNORECASE)

# Analyses yt-dlp simultanées, tous membres confondus (site et extension) : chacune
# lance un solveur deno de 100 à 250 Mo, une rafale a déjà saturé la RAM du NAS.
MAX_CONCURRENT_EXTRACTIONS = 2
_extract_slots = threading.BoundedSemaphore(MAX_CONCURRENT_EXTRACTIONS)


AUDIO_FORMAT = 'bestaudio[ext=webm]/bestaudio[ext=m4a]/bestaudio[ext=mp4]/bestaudio/best'
# YouTube refuse parfois le fichier direct (erreur 403) mais pas le flux HLS du même titre.
AUDIO_FORMAT_HLS = f'bestaudio[protocol^=m3u8]/{AUDIO_FORMAT}'

# Ajout en vidéo : 1080p au plus, H.264 + AAC de préférence (lus partout sans conversion par
# Jellyfin), chapitres et description gardés dans le MP4, miniature en .jpg à côté.
# À qualité égale, flux HLS (m3u8) : YouTube coupe souvent les gros fichiers directs en
# route (erreur 403), et ses morceaux se téléchargent à plusieurs.
VIDEO_OPTS = {
    'format': 'bv*+ba/b',
    'format_sort': ['res:1080', 'vcodec:h264', 'proto:m3u8', 'acodec:aac'],
    'concurrent_fragment_downloads': 4,
    'merge_output_format': 'mp4',
    'postprocessors': [
        {'key': 'FFmpegThumbnailsConvertor', 'format': 'jpg', 'when': 'before_dl'},
        # « 20240115 » serait lu comme une année par Jellyfin
        {'key': 'MetadataParser', 'when': 'pre_process', 'actions': [
            (yt_dlp.postprocessor.MetadataParserPP.Actions.INTERPRET,
             '%(upload_date>%Y-%m-%d)s', '%(meta_date)s')]},
        {'key': 'FFmpegVideoRemuxer', 'preferedformat': 'mp4'},
        {'key': 'FFmpegMetadata'},
    ],
}


# Vidéos : un .srt par langue à côté du MP4, lu par Jellyfin sans conversion.
SUBTITLE_LANGS = ('fr', 'en')
_SRT_TIMES = re.compile(r'(\d+:\d\d:\d\d,\d{3}) --> (\d+:\d\d:\d\d,\d{3})')


def _find_subtitles(info, lang):
    """(adresse, automatique) des sous-titres : ceux de l'auteur d'abord. (None, False) sinon."""
    manual, auto = info.get('subtitles') or {}, info.get('automatic_captions') or {}
    keys = [lang, *sorted(k for k in manual if k.startswith(f'{lang}-'))]
    for tracks, names, is_auto in ((manual, keys, False), (auto, [lang], True)):
        for name in names:
            for track in tracks.get(name) or []:
                if track.get('ext') == 'srt' and track.get('url'):
                    return track['url'], is_auto
    return None, False


def _without_overlaps(srt):
    """YouTube fait chevaucher ses lignes automatiques : chacune s'arrête quand la suivante commence."""
    starts = [m[1] for m in _SRT_TIMES.finditer(srt)][1:] + ['']

    def clip(m, following=iter(starts)):
        start, end, after = m[1], m[2], next(following)
        return f'{start} --> {after if start < after < end else end}'
    return _SRT_TIMES.sub(clip, srt)


class DownloadProgress:
    """Classe pour suivre la progression du téléchargement"""

    def __init__(self):
        self.reset()

    def reset(self):
        self.percent    = 0
        self.downloaded = 0
        self.total      = 0
        self.speed      = "0 KB/s"
        self.eta        = "0s"
        self.status     = "idle"
        self.phase      = "idle"  # idle | downloading | video | converting | organizing | completed | error

    def update(self, d):
        """Callback appelé par yt-dlp pour mettre à jour la progression"""
        video = self.phase == 'video'   # deux fichiers : l'image, puis le son (bien plus petit)
        if d['status'] == 'downloading':
            self.status     = 'downloading'
            self.phase      = 'video' if video else 'downloading'
            self.downloaded = d.get('downloaded_bytes', 0)
            self.total      = d.get('total_bytes', 0) or d.get('total_bytes_estimate', 0)
            # Flux HLS : la taille estimée est fausse au début, le nombre de morceaux est sûr
            done, count = ((d.get('fragment_index') or 0, d['fragment_count']) if d.get('fragment_count')
                           else (self.downloaded, self.total))
            if count > 0:
                percent = int((done / count) * 100)
                self.percent = max(self.percent, percent) if video else percent
            speed = d.get('speed', 0)
            if speed:
                self.speed = f"{speed / 1024:.0f} KB/s"
            eta = d.get('eta', 0)
            if eta:
                self.eta = f"{eta}s"
        elif d['status'] == 'finished' and not video:
            # Bytes downloaded — FFmpeg conversion starts now, not yet complete
            self.phase   = 'converting'
            self.percent = 50  # midpoint: download done, conversion in progress

    def to_dict(self):
        return {
            'status':     self.status,
            'phase':      self.phase,
            'percent':    self.percent,
            'downloaded': self.downloaded,
            'total':      self.total,
            'speed':      self.speed,
            'eta':        self.eta
        }


class YouTubeDownloader:
    """Téléchargeur YouTube avec yt-dlp"""

    def __init__(self, temp_dir, music_dir):
        self.temp_dir  = Path(temp_dir)
        self.music_dir = Path(music_dir)
        self.progress  = DownloadProgress()
        # 2h30 par défaut pour autoriser les mix DJ.
        self.max_duration_seconds = int(os.getenv('MAX_DURATION_SECONDS', '9000'))
        self.temp_dir.mkdir(exist_ok=True, parents=True)
        self.music_dir.mkdir(exist_ok=True, parents=True)
        self.ffmpeg_location = self._find_ffmpeg()
        # Sérialise les téléchargements temp visant le même outtmpl : sans verrou,
        # deux yt-dlp concurrents écriraient au même endroit → corruption.
        self._temp_lock = threading.Lock()

    # ──────────────────────────────────────────────────────────────
    # Téléchargement
    # ──────────────────────────────────────────────────────────────

    def _temp_filename_from_metadata(self, metadata):
        if metadata.get('video'):   # un titre de vidéo peut dépasser la longueur permise
            return f"video-{metadata['video']}"
        return self._clean_filename(
            f"{metadata.get('artist', 'Unknown')} - {metadata.get('title', 'Unknown')}"
        )

    def _cookies_opts(self, cookiefile=None):
        """Option yt-dlp cookiefile si le fichier cookies de l'utilisateur existe.

        Pas de fichier global : chaque appel passe les cookies du propriétaire.
        """
        if cookiefile and Path(cookiefile).is_file():
            return {'cookiefile': str(cookiefile)}
        return {}

    def _download_to_temp(self, url, temp_filename, progress_hook=None, cookiefile=None, video=False,
                          audio_format=AUDIO_FORMAT):
        ydl_opts = {
            'format': audio_format,
            'postprocessors': [{
                'key': 'FFmpegExtractAudio',
                'preferredcodec': 'mp3',
                'preferredquality': '0',
            }],
            'outtmpl': str(self.temp_dir / f'{temp_filename}.%(ext)s'),
            'quiet': True,
            'no_warnings': True,
            'noplaylist': True,
            'writethumbnail': True,
            'nocheckcertificate': True,
            # YouTube exige la résolution de challenges JS (signature/n) : sans runtime JS
            # certains clients ne renvoient aucun format → "Requested format is not available".
            # deno (image Docker) + composants EJS distants restaurent les formats audio.
            'remote_components': ['ejs:github'],
        }
        if video:
            ydl_opts.update(VIDEO_OPTS)
        ydl_opts.update(self._cookies_opts(cookiefile))
        if progress_hook is not None:
            ydl_opts['progress_hooks'] = [progress_hook]
        if self.ffmpeg_location:
            ydl_opts['ffmpeg_location'] = self.ffmpeg_location

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            if video:
                self._save_subtitles(ydl, info, self.temp_dir / temp_filename)

    def _save_subtitles(self, ydl, info, base):
        """Écrit <base>.<langue>.srt. Un refus de YouTube (429, fréquent sur les traductions)
        ne fait jamais échouer la vidéo. Retourne les langues écrites."""
        saved = []
        for lang in SUBTITLE_LANGS:
            try:
                url, is_auto = _find_subtitles(info or {}, lang)
                if not url:
                    continue
                srt = ydl.urlopen(url).read().decode('utf-8')
                if not _SRT_TIMES.search(srt):
                    continue
                Path(f'{base}.{lang}.srt').write_text(_without_overlaps(srt) if is_auto else srt,
                                                      encoding='utf-8')
                saved.append(lang)
            except Exception as e:
                logger.warning(f"   ⚠️ Sous-titres « {lang} » non récupérés: {e}")
        return saved

    def download(self, url, metadata, cookiefile=None, cancelled=None, hls=False):
        """
        Télécharge une vidéo YouTube en MP3, ou en MP4 si metadata['video'] (son identifiant).

        Args:
            url (str): URL YouTube ou YouTube Music
            metadata (dict): {artist, album, title, year}
            cancelled (callable): vrai → le téléchargement s'interrompt
            hls (bool): son par le flux HLS, après un refus du fichier direct (403)

        Returns:
            dict: {success, file_path, error}
        """
        try:
            logger.info(f"⬇️  Téléchargement: {metadata.get('title', 'Unknown')}")

            url = self._normalize_url(url)
            logger.info(f"   URL: {url}")

            temp_filename = self._temp_filename_from_metadata(metadata)
            video = bool(metadata.get('video'))
            downloaded_file = self.temp_dir / f"{temp_filename}.{'mp4' if video else 'mp3'}"
            if downloaded_file.exists():
                self.progress.reset()
                self.progress.phase   = 'organizing'
                self.progress.percent = 90
                logger.info(f"   ♻️ Cache utilisé: {downloaded_file.name}")
                return {
                    'success':    True,
                    'file_path':  str(downloaded_file),
                    'media_mode': 'mp3',
                    'metadata':   metadata,
                    'timestamp':  datetime.now().isoformat()
                }

            self.progress.reset()
            self.progress.status = 'downloading'
            self.progress.phase  = 'video' if video else 'downloading'

            def hook(d):
                if cancelled and cancelled():
                    raise yt_dlp.utils.DownloadCancelled('Arrêté par l\'utilisateur')
                self.progress.update(d)

            # Sous verrou : évite deux yt-dlp concurrents sur le même outtmpl.
            with self._temp_lock:
                if not downloaded_file.exists():
                    self._download_to_temp(url, temp_filename, progress_hook=hook,
                                            cookiefile=cookiefile, video=video,
                                            audio_format=AUDIO_FORMAT_HLS if hls else AUDIO_FORMAT)

            if not downloaded_file.exists():
                raise FileNotFoundError(f"Fichier introuvable après conversion: {downloaded_file}")

            self.progress.phase   = 'organizing'
            self.progress.percent = 90
            logger.info(f"   ✅ Téléchargé: {downloaded_file.name}")

            return {
                'success':    True,
                'file_path':  str(downloaded_file),
                'media_mode': 'mp3',
                'metadata':   metadata,
                'timestamp':  datetime.now().isoformat()
            }

        except Exception as e:
            logger.error(f"❌ Téléchargement échoué: {e}")
            self.progress.status = 'error'
            return {
                'success':   False,
                'error':     str(e),
                'timestamp': datetime.now().isoformat()
            }

    def get_progress(self):
        """Retourne la progression actuelle"""
        return self.progress.to_dict()

    # ──────────────────────────────────────────────────────────────
    # Extraction de métadonnées
    # ──────────────────────────────────────────────────────────────

    def _extract_info(self, url, ydl_opts):
        """Appel yt-dlp sans téléchargement, après attente d'un créneau. Le créneau ne couvre
        que cet appel : un album en relance un pour son 1er titre et se bloquerait sinon."""
        with _extract_slots, yt_dlp.YoutubeDL(ydl_opts) as ydl:
            return ydl.extract_info(url, download=False)

    def extract_metadata(self, url, cookiefile=None):
        """
        Extrait les métadonnées d'une vidéo YouTube sans la télécharger.

        Returns:
            dict: {success, metadata: {title, artist, album, year, thumbnail_url}, error}
        """
        try:
            url = self._normalize_url(url)
            logger.info(f"🔍 Extraction métadonnées: {url}")

            ydl_opts = {
                'quiet':         True,
                'no_warnings':   True,
                'skip_download': True,
                'noplaylist':    True,
                # format requis sinon yt-dlp tente une sélection qui peut échouer
                'format':        'bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio/best',
                # challenges JS (signature/n) : cf. _download_to_temp
                'remote_components': ['ejs:github'],
            }
            ydl_opts.update(self._cookies_opts(cookiefile))

            info = self._extract_info(url, ydl_opts)

            if info.get('live_status') == 'is_live':   # sans fin : bloquerait la file de tous
                raise ValueError('Ce direct est en cours : ajoute-le une fois terminé.')

            duration = int(info.get('duration') or 0)
            if self.max_duration_seconds > 0 and duration > self.max_duration_seconds:
                raise ValueError(
                    f"Vidéo trop longue ({duration}s > {self.max_duration_seconds}s max)"
                )

            title    = info.get('title', 'Unknown Title')
            uploader = info.get('uploader') or info.get('channel') or 'Unknown Artist'
            artist   = info.get('artist') or info.get('creator') or uploader
            album    = info.get('album', 'Unknown Album')

            logger.debug(
                f"   yt-dlp raw: artist={info.get('artist')!r} "
                f"creator={info.get('creator')!r} uploader={info.get('uploader')!r} "
                f"channel={info.get('channel')!r} → resolved={artist!r}"
            )

            release_year = str(info.get('release_year') or '')
            release_date = info.get('release_date') or info.get('upload_date', '')
            year = release_year[:4] if release_year else (release_date[:4] if len(release_date) >= 4 else '')

            artists = self._artist_list(info.get('artists') or info.get('creators'), uploader)
            artist  = artists[0] if artists else 'Unknown Artist'
            title   = self._strip_artist_prefix(title, artists + [artist, uploader])

            metadata = {
                'title':         title,
                'artist':        artist,
                'artists':       artists,
                'album_artist':  next(iter(self._artist_list(info.get('album_artists'))), ''),
                'uploader':      uploader,
                # Ajout en vidéo : titre complet et chaîne, tels qu'affichés sur YouTube
                'video_title':   info.get('title') or '',
                'channel':       info.get('channel') or uploader,
                'album':         album,
                'year':          year,
                'track_number':  info.get('track_number') or '',
                'thumbnail_url': info.get('thumbnail', ''),
                'duration':      duration,
                'view_count':    info.get('view_count', 0)
            }

            thumbs = info.get('thumbnails') or []
            thumb_candidates = []
            if isinstance(thumbs, list):
                for t in thumbs:
                    if not isinstance(t, dict):
                        continue
                    u = (t.get('url') or '').strip()
                    if u and u not in thumb_candidates:
                        thumb_candidates.append(u)
            if metadata['thumbnail_url'] and metadata['thumbnail_url'] not in thumb_candidates:
                thumb_candidates.insert(0, metadata['thumbnail_url'])
            metadata['thumbnail_candidates'] = thumb_candidates

            logger.info(f"   ✅ {artist} — {title} ({album}, {year})")
            return {'success': True, 'metadata': metadata, 'timestamp': datetime.now().isoformat()}

        except Exception as e:
            logger.error(f"❌ Extraction métadonnées: {e}")
            return {'success': False, 'error': str(e), 'timestamp': datetime.now().isoformat()}

    def find_replacement(self, url, metadata, duration, cookiefile=None):
        """Version actuelle d'un titre retiré de YouTube, sinon None. Les labels remettent
        souvent un titre en ligne sous un autre identifiant ; les playlists gardent l'ancien.
        Même titre, chaîne de l'artiste et même durée (à 3 s près) : jamais une reprise."""
        def same(text):
            text = unicodedata.normalize('NFKD', str(text or '')).casefold()
            return ''.join(c for c in text if c.isalnum())

        artists = [a for a in [metadata.get('artist'), *(metadata.get('artists') or [])] if same(a)]
        title   = same(metadata.get('title'))
        if not (artists and title and duration):
            return None
        try:
            found = self._extract_info(f"ytsearch10:{artists[0]} {metadata['title']}", {
                'quiet': True, 'no_warnings': True, 'skip_download': True, 'extract_flat': True,
                **self._cookies_opts(cookiefile)})
        except Exception as e:
            logger.warning(f"⚠️ Recherche d'une autre version impossible : {e}")
            return None
        for entry in found.get('entries') or []:
            channel = self._one_name(entry.get('channel') or entry.get('uploader'))
            name    = self._strip_artist_prefix(_VIDEO_MENTION.sub('', entry.get('title') or ''), [channel])
            if (entry.get('id') and entry['id'] not in url
                    and same(name) == title and same(channel) in map(same, artists)
                    and abs((entry.get('duration') or 0) - duration) <= 3):
                return f"https://music.youtube.com/watch?v={entry['id']}"
        return None

    def extract_playlist_metadata(self, url, cookiefile=None):
        """
        Extrait les métadonnées d'un album ou playlist YouTube Music.

        Returns:
            dict: {success, type, title, artist, songs: [{title, artist, url, duration}], ...}
        """
        try:
            logger.info(f"💿 Extraction playlist: {url}")
            is_music_youtube = 'music.youtube.com' in url
            track_base_url   = 'https://music.youtube.com' if is_music_youtube else 'https://www.youtube.com'

            ydl_opts = {
                'quiet':          True,
                'no_warnings':    True,
                'skip_download':  True,
                'extract_flat':   'in_playlist',
            }
            ydl_opts.update(self._cookies_opts(cookiefile))

            info = self._extract_info(url, ydl_opts)

            if 'entries' not in info:
                return {'success': False, 'error': 'URL ne contient pas de playlist/album'}

            # YouTube donne un identifiant OLAK5uy_… aux albums (y compris via /browse/MPREb_…) ;
            # tout le reste (PL…, RDCLAK5uy_…, LM) est une playlist.
            playlist_type  = ('album' if str(info.get('id') or '').startswith('OLAK5uy_')
                              or 'OLAK5uy_' in url or '/browse/MPREb_' in url else 'playlist')
            playlist_title = info.get('title', 'Unknown Playlist')

            if playlist_title.startswith('Album - '):
                playlist_title = playlist_title[8:]

            playlist_artist = next(iter(self._artist_list(
                info.get('album_artists') or info.get('artists') or info.get('creators'),
                info.get('uploader') or info.get('channel'))), 'Unknown Artist')
            # Les pistes d'un album ne donnent que la chaîne (« Earth Wind & Fire ») :
            # celle du 1er titre est remplacée par le vrai nom (« Earth, Wind & Fire »).
            channel_names = {}

            playlist_thumbnail = info.get('thumbnail') or ''
            playlist_thumb_candidates = []
            thumbs = info.get('thumbnails') or []
            if isinstance(thumbs, list):
                for t in thumbs:
                    if not isinstance(t, dict):
                        continue
                    u = (t.get('url') or '').strip()
                    if u and u not in playlist_thumb_candidates:
                        playlist_thumb_candidates.append(u)
            if not playlist_thumbnail:
                if isinstance(thumbs, list) and thumbs:
                    best = thumbs[-1] if isinstance(thumbs[-1], dict) else {}
                    playlist_thumbnail = (best.get('url') or '').strip()

            playlist_year = ''

            # Fallback : extraire l'artiste depuis la première chanson
            if playlist_type == 'album' and str(playlist_artist or '').lower() in ('none', '', 'unknown artist'):
                logger.info("   🔍 Artiste non trouvé, extraction depuis la première chanson…")
                first_entry = info['entries'][0] if info['entries'] else None
                if first_entry and first_entry.get('id'):
                    try:
                        first_song_url  = f"{track_base_url}/watch?v={first_entry['id']}"
                        first_song_info = self.extract_metadata(first_song_url, cookiefile=cookiefile)
                        if first_song_info['success']:
                            playlist_artist = first_song_info['metadata'].get('artist') or 'Unknown Artist'
                            channel_names[self._one_name(first_song_info['metadata'].get('uploader'))] = playlist_artist
                            playlist_year   = first_song_info['metadata'].get('year', '')
                            logger.info(f"   ✅ Artiste via première chanson: {playlist_artist}")
                    except Exception as e:
                        logger.warning(f"   ⚠️ Impossible d'extraire l'artiste: {e}")

            # Fallback depuis le titre (format "Titre - Artiste")
            if playlist_type == 'album' and (not playlist_artist or playlist_artist == 'Unknown Artist'):
                if ' - ' in playlist_title:
                    parts = playlist_title.split(' - ')
                    if len(parts) >= 2 and parts[0].strip().lower() != 'album':
                        playlist_artist = self._primary_artist(parts[-1])

            songs          = []
            total_duration = 0

            for entry in info['entries']:
                if entry is None:
                    continue
                entry_title = entry.get('title') or 'Unknown'
                if entry_title in ('[Private video]', '[Deleted video]'):
                    continue
                raw_artist = (
                    entry.get('channel') or entry.get('uploader') or playlist_artist
                )
                song_artists = [channel_names.get(a, a) for a in self._artist_list(
                    entry.get('artists') or entry.get('creators'), raw_artist)]
                song_artist  = song_artists[0] if song_artists else 'Unknown Artist'

                # Fallback utile sur certains albums YT Music: "Artist - Title"
                if song_artist == 'Unknown Artist' and ' - ' in entry_title:
                    title_parts = entry_title.split(' - ', 1)
                    maybe_artist = self._primary_artist(title_parts[0])
                    if maybe_artist and maybe_artist != 'Unknown Artist':
                        song_artist  = maybe_artist
                        song_artists = [maybe_artist]
                        entry_title = title_parts[1].strip() or entry_title

                # Retire le préfixe « Artiste - » redondant même quand l'artiste
                # est déjà connu (cas du bug : 1 titre gardait « artiste - » collé).
                # Les playlists contiennent souvent des clips : « Titre (Official Music Video) »
                entry_title = _VIDEO_MENTION.sub('', entry_title).strip() or entry_title
                entry_title = self._strip_artist_prefix(
                    entry_title, song_artists + [song_artist, raw_artist, playlist_artist]
                )

                entry_id = (entry.get('id') or '').strip()
                entry_url = (entry.get('url') or '').strip()
                if entry_url and not re.match(r'^https?://', entry_url, flags=re.IGNORECASE):
                    # yt-dlp extract_flat peut retourner seulement l'ID vidéo ici.
                    if entry_id:
                        entry_url = f"{track_base_url}/watch?v={entry_id}"
                    else:
                        entry_url = f"{track_base_url}/watch?v={entry_url}"
                if not entry_url and entry_id:
                    entry_url = f"{track_base_url}/watch?v={entry_id}"

                song = {
                    'title':        entry_title,
                    'artist':       song_artist,
                    'artists':      song_artists,
                    'url':          entry_url,
                    'id':           entry_id,
                    'duration':     entry.get('duration') or 0,
                    'track_number': entry.get('playlist_index') or len(songs) + 1,
                }
                songs.append(song)
                total_duration += song['duration']

            if not playlist_thumbnail and songs:
                first_song = songs[0]
                first_id = (first_song.get('id') or '').strip()
                if first_id:
                    playlist_thumbnail = f"https://i.ytimg.com/vi/{first_id}/hqdefault.jpg"

            if playlist_thumbnail and playlist_thumbnail not in playlist_thumb_candidates:
                playlist_thumb_candidates.insert(0, playlist_thumbnail)

            logger.info(f"   ✅ {len(songs)} chansons — {playlist_title} / {playlist_artist} ({total_duration // 60}min)")

            return {
                'success':        True,
                'type':           playlist_type,
                'title':          playlist_title,
                'artist':         playlist_artist,
                'year':           playlist_year,
                'thumbnail_url':  playlist_thumbnail,
                'thumbnail_candidates': playlist_thumb_candidates,
                'songs':          songs,
                'total_songs':    len(songs),
                'total_duration': total_duration,
                'timestamp':      datetime.now().isoformat()
            }

        except Exception as e:
            logger.error(f"❌ Extraction playlist: {e}")
            return {'success': False, 'error': str(e), 'timestamp': datetime.now().isoformat()}

    # ──────────────────────────────────────────────────────────────
    # Utilitaires privés
    # ──────────────────────────────────────────────────────────────

    def _normalize_url(self, url):
        # yt-dlp gère nativement music.youtube.com — ne pas convertir pour
        # préserver l'accès aux contenus exclusifs YouTube Music.
        return url

    def _detect_type(self, url: str) -> str:
        """Retourne 'song' ou 'playlist' à partir de l'URL YouTube."""
        try:
            from urllib.parse import parse_qs, urlparse

            parsed = urlparse((url or '').strip())
            qs = parse_qs(parsed.query or '')

            if 'v' in qs and qs.get('v'):
                return 'song'
            if 'list' in qs and qs.get('list'):
                return 'playlist'
            if '/browse/' in (parsed.path or '').lower():
                return 'playlist'
        except Exception:
            return 'song'

        return 'song'

    def _one_name(self, name):
        """Nom d'une chaîne YouTube = un seul artiste : juste sans « - Topic » ni « Official »."""
        return re.sub(r'(?<=\S)(?: - Topic| Official)$', '', str(name or '').strip())

    def _split_artists(self, artist):
        """Découpe un texte libre « A & B, C ». Dernier recours : rien n'y distingue un
        groupe d'une collaboration. « and » et « / » collé (AC/DC) ne coupent pas."""
        parts = re.split(r'\s*[,;|&]\s*|\s+(?:/|et)\s+', self._one_name(artist), flags=re.IGNORECASE)
        return [p.strip() for p in parts if p.strip()]

    def _artist_list(self, info_artists, channel='', text=''):
        """Artistes du plus fiable au moins fiable, sans doublon :
        1. liste yt-dlp : YT Music y sépare déjà les artistes, chaque entrée est un nom
           entier (« AC/DC », « Tyler, The Creator ») ; seul un « A feat. B » est séparé ;
        2. nom de la chaîne : un seul artiste ;
        3. texte libre, découpé."""
        if isinstance(info_artists, list) and any(info_artists):
            names = [n for a in info_artists if a
                     for n in re.split(r'\s+(?:featuring|feat\.?|ft\.)\s+', self._one_name(a), flags=re.IGNORECASE)]
        elif self._one_name(channel):
            names = [self._one_name(channel)]
        else:
            names = self._split_artists(text)
        return list(dict.fromkeys(n for n in names if n))

    def _primary_artist(self, artist):
        """Premier artiste d'un texte libre."""
        parts = self._split_artists(artist)
        return parts[0] if parts else 'Unknown Artist'

    def _strip_artist_prefix(self, title, artists):
        """Retire un préfixe « Artiste - » redondant en tête de titre.

        YT Music laisse parfois « Artiste - Titre » dans le champ titre même
        quand l'artiste est par ailleurs correctement identifié. On ne coupe que
        si le préfixe correspond exactement à un artiste connu (sinon on
        risquerait d'abîmer un titre contenant légitimement « - »).
        """
        parts = re.split(r'\s+[-–—]\s+|:\s+', title or '', maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            return title
        prefix, rest = parts[0], parts[1].strip()
        prefix_norm = prefix.strip().casefold()
        for a in artists:
            if a and str(a).strip().casefold() == prefix_norm:
                return rest
        return title

    def _clean_filename(self, name):
        """Nettoie un nom de fichier (supprime les caractères interdits)."""
        for char in '<>:"/\\|?*':
            name = name.replace(char, '')
        return name.strip()

    def _find_ffmpeg(self):
        """
        Détecte FFmpeg dans le PATH (prioritaire en environnement Docker/Linux).
        Retourne le dossier parent du binaire, ou None si introuvable.
        """
        ffmpeg_path = shutil.which('ffmpeg')
        if ffmpeg_path:
            logger.info(f"🔧 FFmpeg détecté: {ffmpeg_path}")
            return str(Path(ffmpeg_path).parent)
        logger.warning("⚠️ FFmpeg non trouvé dans le PATH — la conversion MP3 sera impossible.")
        return None
