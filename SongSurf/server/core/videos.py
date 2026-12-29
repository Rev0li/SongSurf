"""
Rangement des vidéos (admin) : <VIDEO_DIR>/<Chaîne>/<Titre>.mp4, avec la miniature à côté
(<Titre>.jpg) et les sous-titres (<Titre>.fr.srt, <Titre>.en.srt). Jellyfin affiche le nom du fichier comme titre.
"""
import logging
import shutil
from pathlib import Path

from mutagen.mp4 import MP4
from yt_dlp.utils import sanitize_filename

from downloader import SUBTITLE_LANGS
from organizer import MusicOrganizer

logger = logging.getLogger('songsurf')

MAX_NAME_BYTES = 200   # un nom de fichier tient en 255 octets ; un emoji en prend 4


def _file_name(text, default: str) -> str:
    """Nom sûr et fidèle : « Pourquoi ? » garde un « ？ » autorisé dans un nom de fichier."""
    name = sanitize_filename(str(text or '').strip())
    return name.encode()[:MAX_NAME_BYTES].decode(errors='ignore').strip(' .') or default


def _is_same_video(path: Path, video_id: str) -> bool:
    """yt-dlp écrit l'adresse de la vidéo dans le commentaire du MP4."""
    try:
        return any(video_id in str(c) for c in (MP4(path).tags or {}).get('\xa9cmt', []))
    except Exception:
        return False


class VideoOrganizer(MusicOrganizer):
    """Même usage que MusicOrganizer dans le worker : target_exists() puis organize()."""

    def compute_target(self, metadata) -> Path:
        """Emplacement de la vidéo. Une autre vidéo du même nom dans la chaîne → « Titre (2) »."""
        channel = self._canonical_name(_file_name(metadata.get('artist'), 'Chaîne inconnue'),
                                       self._existing_dir_names(self.music_dir))
        title  = _file_name(metadata.get('title'), 'Sans titre')
        folder = self.music_dir / channel
        target, n = folder / f'{title}.mp4', 1
        while target.exists() and not _is_same_video(target, metadata['video']):
            n += 1
            target = folder / f'{title} ({n}).mp4'
        return target

    def target_exists(self, metadata) -> bool:
        return self.compute_target(metadata).exists()

    def organize(self, file_path, metadata) -> dict:
        source = Path(file_path)
        try:
            target = self.compute_target(metadata)
            target.parent.mkdir(parents=True, exist_ok=True)
            thumbnail = self._find_thumbnail(source)
            if thumbnail:
                shutil.move(thumbnail, target.with_name(f'{target.stem}{thumbnail.suffix}'))
            for lang in SUBTITLE_LANGS:
                subtitles = source.with_name(f'{source.stem}.{lang}.srt')
                if subtitles.exists():
                    shutil.move(subtitles, target.with_name(f'{target.stem}.{lang}.srt'))
            # Autre disque : la copie dure. Le nom final n'apparaît qu'une fois complète,
            # sinon Jellyfin analyserait une vidéo tronquée.
            partial = target.with_name(f'.{metadata["video"]}.part')
            try:
                shutil.move(source, partial)
                partial.replace(target)
            finally:
                partial.unlink(missing_ok=True)
            return {'success': True, 'final_path': str(target.relative_to(self.music_dir))}
        except Exception as e:
            logger.error(f"❌ Erreur rangement vidéo: {e}")
            return {'success': False, 'error': str(e)}
