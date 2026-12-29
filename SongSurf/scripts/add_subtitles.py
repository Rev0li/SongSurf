"""Ajoute les sous-titres manquants aux vidéos déjà rangées. Relançable.

Sur le NAS : docker exec songsurf python tools/add_subtitles.py [fichier de cookies]
"""
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))          # image : /app
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'server'))  # dépôt

import yt_dlp
from mutagen.mp4 import MP4

from core import config, queue
from downloader import SUBTITLE_LANGS

PAUSE = 10   # secondes entre deux vidéos : YouTube limite les demandes


def main(cookiefile=None):
    opts = {'quiet': True, 'no_warnings': True, 'skip_download': True, 'noplaylist': True,
            'remote_components': ['ejs:github'], **queue.downloader._cookies_opts(cookiefile)}
    for video in sorted(config.VIDEO_DIR.glob('*/*.mp4')):
        if video.name.startswith('.'):
            continue
        base = video.with_suffix('')
        if all(Path(f'{base}.{lang}.srt').exists() for lang in SUBTITLE_LANGS):
            continue
        try:
            found = re.search(r'[?&]v=([\w-]{11})', ' '.join((MP4(video).tags or {}).get('\xa9cmt', [])))
            if not found:
                print(f'? {video.name} : adresse YouTube inconnue')
                continue
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(f'https://www.youtube.com/watch?v={found[1]}', download=False)
                saved = queue.downloader._save_subtitles(ydl, info, base)
            print(f'{video.name} : {", ".join(saved) or "aucun"}', flush=True)
        except Exception as e:
            print(f'! {video.name} : {e}', flush=True)
        time.sleep(PAUSE)


if __name__ == '__main__':
    main(*sys.argv[1:2])
