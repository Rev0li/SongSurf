"""
/api/queue-direct : une rafale de l'extension ne lance pas plus de
MAX_CONCURRENT_EXTRACTIONS extractions yt-dlp à la fois.
"""
import threading
import time
from unittest.mock import patch

from routes import extension


def test_extractions_are_capped():
    running = 0
    peak = 0
    lock = threading.Lock()

    def fake_extract(*_args, **_kwargs):
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        time.sleep(0.05)
        with lock:
            running -= 1

    with patch.object(extension, '_queue_direct_extract', side_effect=fake_extract), \
         patch.object(extension, '_user_cookies_file', return_value='cookies.txt'):
        threads = [
            threading.Thread(target=extension._queue_direct_async,
                             args=('https://music.youtube.com/watch?v=x', 'song', {}, None))
            for _ in range(10)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5)

    assert peak == extension.MAX_CONCURRENT_EXTRACTIONS


def test_site_and_extension_share_one_cap(tmp_path):
    # Albums et titres mélangés ; chaque album relance une analyse pour son 1er titre :
    # tout doit finir (pas de blocage) sans dépasser la limite commune.
    import downloader as dl_mod
    dl = dl_mod.YouTubeDownloader(tmp_path / 't', tmp_path / 'm')
    running = peak = 0
    lock = threading.Lock()

    class FakeYDL:
        def __init__(self, opts): self.flat = 'extract_flat' in opts
        def __enter__(self): return self
        def __exit__(self, *_): return False
        def extract_info(self, *_a, **_k):
            nonlocal running, peak
            with lock:
                running += 1
                peak = max(peak, running)
            time.sleep(0.02)
            with lock:
                running -= 1
            return {'title': 'x', 'entries': [{'id': 'a', 'title': 't'}]} if self.flat else {'title': 'x'}

    results = []
    with patch.object(dl_mod.yt_dlp, 'YoutubeDL', FakeYDL):
        threads = [threading.Thread(target=lambda f=f: results.append(f('https://music.youtube.com/x')['success']),
                                    daemon=True)
                   for f in [dl.extract_playlist_metadata, dl.extract_metadata] * 6]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5)
    assert results == [True] * 12
    assert peak == dl_mod.MAX_CONCURRENT_EXTRACTIONS
