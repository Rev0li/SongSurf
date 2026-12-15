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
