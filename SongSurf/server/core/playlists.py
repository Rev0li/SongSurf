"""
Playlists : un dossier « Playlists/<nom>/ » et son fichier <nom>.m3u8, que Jellyfin
importe comme une vraie playlist. Chemins relatifs : valables quel que soit le montage.
"""
import logging
from pathlib import Path

from core.fsfilter import PLAYLISTS_DIR
from library_audit import _read_tags

logger = logging.getLogger('songsurf')


def is_playlist_dir(folder: Path) -> bool:
    return folder.parent.name == PLAYLISTS_DIR


def _track_no(mp3: Path) -> int:
    n = str(_read_tags(mp3)['track_number'] or '').split('/')[0]
    return int(n) if n.isdigit() else 10 ** 6      # sans numéro : à la fin


def refresh_playlist(folder: Path, old_name: str = '') -> None:
    """Réécrit le .m3u8 d'un dossier de playlist d'après les titres présents, dans
    l'ordre des numéros de piste. Sans effet ailleurs, jamais bloquant.
    `old_name` : ancien nom du dossier, dont le .m3u8 est retiré."""
    try:
        if old_name and old_name != folder.name:
            (folder / f'{old_name}.m3u8').unlink(missing_ok=True)
        if not is_playlist_dir(folder) or not folder.is_dir():
            return
        mp3s = [f for f in folder.iterdir() if f.is_file() and f.suffix.lower() == '.mp3']
        mp3s.sort(key=lambda f: (_track_no(f), f.name.lower()))
        tmp = folder / '.playlist.tmp'
        tmp.write_text('\n'.join(['#EXTM3U', *(f.name for f in mp3s)]) + '\n', encoding='utf-8')
        tmp.replace(folder / f'{folder.name}.m3u8')
    except Exception as e:
        logger.warning(f"⚠️ Fichier de playlist non mis à jour ({folder.name}) : {e}")
