"""Vidéos YouTube (admin) : droits, rangement, doublons, avancement."""
import io
import os
import shutil
import struct
from unittest.mock import patch

import pytest
from mutagen.mp4 import MP4

from test_app_routes import (ADMIN_DIR, _drain_queue, admin_headers, auth_headers, flask_setup,  # noqa: F401
                             give_cookies)
from core import config, progress, queue as core_queue, worker
from core.videos import VideoOrganizer
from downloader import DownloadProgress, _find_subtitles, _without_overlaps

VID = 'jNQXAC9IVRw'
URL = f'https://www.youtube.com/watch?v={VID}'


@pytest.fixture
def tiny_mp4(tmp_path):
    """Le plus petit MP4 que mutagen sache étiqueter : ni piste ni image."""
    def atom(name, data=b''):
        return struct.pack('>I4s', len(data) + 8, name) + data
    f = tmp_path / 'tiny.mp4'
    f.write_bytes(atom(b'ftyp', b'isom\0\0\0\0') + atom(b'moov', atom(b'mvhd', b'\0' * 12 + b'\0\0\0\1' + b'\0' * 84)) + atom(b'mdat', b'x'))
    return f


def staged(tmp_path, tiny_mp4, video_id):
    """Ce que laisse yt-dlp : le MP4 (adresse en commentaire) et sa miniature."""
    f = tmp_path / f'video-{video_id}.mp4'
    shutil.copy(tiny_mp4, f)
    tags = MP4(f)
    tags['\xa9cmt'] = f'https://www.youtube.com/watch?v={video_id}'
    tags.save()
    f.with_suffix('.jpg').write_bytes(b'jpg')
    return f


@pytest.mark.parametrize('url,expected', [
    (URL, VID), (f'https://youtu.be/{VID}?si=x', VID), (f'https://www.youtube.com/shorts/{VID}', VID),
    (f'https://www.youtube.com/live/{VID}?t=3', VID), (f'https://music.youtube.com/watch?list=PLx&v={VID}', VID),
    ('https://www.youtube.com/playlist?list=PLabcdefghijk', None), ('https://youtu.be/../../etc', None),
])
def test_video_id(url, expected):
    assert core_queue._video_id(url) == expected


def test_only_admin_can_add_a_video(flask_setup):
    c, _, _, app_mod = flask_setup
    give_cookies(app_mod)
    give_cookies(app_mod, ADMIN_DIR)
    _drain_queue(app_mod)
    body = {'url': URL, 'title': 'T', 'artist': 'Chaîne', 'video': True}
    r = c.post('/api/download', json=body, headers=auth_headers())
    assert r.status_code == 403 and r.get_json()['code'] == 'admin_only'
    assert core_queue.store.pending_count() == 0
    assert c.post('/api/download', json={**body, 'url': 'https://www.youtube.com/playlist?list=PLx'},
                  headers=admin_headers()).status_code == 400
    assert c.post('/api/download', json=body, headers=admin_headers()).status_code == 200
    assert core_queue.store.pending_for(ADMIN_DIR)[0]['metadata'] == {
        'artist': 'Chaîne', 'title': 'T', 'album': '', 'video': VID}
    _drain_queue(app_mod)


def test_worker_files_the_video_and_refuses_members(flask_setup, tmp_path, tiny_mp4):
    c, music, _, app_mod = flask_setup
    give_cookies(app_mod, ADMIN_DIR)
    _drain_queue(app_mod)
    videos = tmp_path / 'videos'
    item = {'url': URL, 'metadata': {'artist': 'Chaîne', 'title': 'Pourquoi ?', 'album': '', 'video': VID}}
    with patch.object(config, 'VIDEO_DIR', videos), patch.object(worker, 'lookup_genres') as genres, \
         patch.object(core_queue.downloader, 'download') as download:
        download.return_value = {'success': True, 'file_path': str(staged(tmp_path, tiny_mp4, VID))}
        worker._process_song({**item, 'user_key': ADMIN_DIR, 'user_role': 'member'})
        assert not download.called and not videos.exists()
        worker._process_song({**item, 'user_key': ADMIN_DIR, 'user_role': 'admin'})
        worker._process_song({**item, 'user_key': ADMIN_DIR, 'user_role': 'admin'})   # déjà là
        assert download.call_count == 1 and not genres.called
    assert sorted(p.name for p in (videos / 'Chaîne').iterdir()) == ['Pourquoi ？.jpg', 'Pourquoi ？.mp4']
    assert not (music / ADMIN_DIR / 'Chaîne').exists()
    last = c.get('/api/history', headers=admin_headers()).get_json()['entries'][:3]
    assert [e['status'] for e in last] == ['skipped', 'done', 'error']
    assert last[0]['file_path'] == last[1]['file_path'] == 'Chaîne/Pourquoi ？.mp4'


def test_failed_video_leaves_nothing_behind(flask_setup):
    _, _, _, app_mod = flask_setup
    give_cookies(app_mod, ADMIN_DIR)
    left = core_queue.downloader.temp_dir / f'video-{VID}.f137.mp4'

    def fail(*_, **__):
        left.write_bytes(b'x')
        return {'success': False, 'error': 'coupure'}
    with patch.object(core_queue.downloader, 'download', side_effect=fail):
        worker._process_song({'url': URL, 'user_key': ADMIN_DIR, 'user_role': 'admin',
                              'metadata': {'artist': 'C', 'title': 'T', 'album': '', 'video': VID}})
    assert not left.exists()


def test_same_title_other_video_is_kept(tmp_path, tiny_mp4):
    org = VideoOrganizer(tmp_path / 'videos')
    first, second = ({'artist': 'C', 'title': 'Direct', 'video': v} for v in ('aaaaaaaaaaa', 'bbbbbbbbbbb'))
    assert org.organize(staged(tmp_path, tiny_mp4, 'aaaaaaaaaaa'), first)['final_path'] == 'C/Direct.mp4'
    assert org.target_exists(first) and not org.target_exists(second)
    assert org.organize(staged(tmp_path, tiny_mp4, 'bbbbbbbbbbb'), second)['final_path'] == 'C/Direct (2).mp4'
    assert org.target_exists(second)


@pytest.mark.parametrize('name', ['..', '.', '../../x', '/etc/x', '', '🎬' * 100, 'a\x00b', '.caché'])
def test_names_stay_inside_the_video_folder(tmp_path, name):
    org = VideoOrganizer(tmp_path / 'videos')
    target = org.compute_target({'artist': name, 'title': name, 'video': VID})
    assert target.resolve().relative_to((tmp_path / 'videos').resolve()).parts == target.parts[-2:]
    assert all(0 < len(os.fsencode(p)) <= 255 and not p.startswith('.') for p in target.parts[-2:])


def test_video_progress_follows_the_download_and_never_goes_back():
    p = DownloadProgress()
    p.phase = 'video'
    seen = []
    for d in ({'status': 'downloading', 'downloaded_bytes': 50, 'total_bytes': 100},
              {'status': 'downloading', 'downloaded_bytes': 9, 'total_bytes_estimate': 9,   # HLS
               'fragment_index': 1, 'fragment_count': 100},
              {'status': 'finished'},
              {'status': 'downloading', 'downloaded_bytes': 1, 'total_bytes': 10}):   # le son
        p.update(d)
        seen.append(progress._song_percent(p.phase, p.percent, 999, 5))
    assert seen == [45.0, 45.0, 45.0, 45.0]


SRT = ('1\n00:00:03,880 --> 00:00:11,400\nIl existe un format\n\n'
       '2\n00:00:07,800 --> 00:00:13,680\nassez unique\n')


def test_subtitles_prefer_the_author_over_automatic_ones():
    def tracks(name):
        return [{'ext': 'vtt', 'url': 'vtt'}, {'ext': 'srt', 'url': name}]
    info = {'subtitles': {'en-US': tracks('auteur')}, 'automatic_captions': {'en': tracks('auto'), 'fr': tracks('trad')}}
    assert _find_subtitles(info, 'en') == ('auteur', False)
    assert _find_subtitles(info, 'fr') == ('trad', True)
    assert _find_subtitles({}, 'fr') == (None, False)


def test_automatic_lines_no_longer_overlap():
    clean = _without_overlaps(SRT)
    assert '00:00:03,880 --> 00:00:07,800' in clean and '00:00:07,800 --> 00:00:13,680' in clean
    assert _without_overlaps(clean) == clean


def test_refused_subtitles_do_not_fail_the_video(tmp_path):
    class Ydl:
        def urlopen(self, url):
            if url == 'refus':
                raise OSError('HTTP Error 429: Too Many Requests')
            return io.BytesIO(SRT.encode())
    info = {'automatic_captions': {'fr': [{'ext': 'srt', 'url': 'refus'}], 'en': [{'ext': 'srt', 'url': 'ok'}]}}
    save = core_queue.downloader._save_subtitles
    assert save(Ydl(), info, tmp_path / 'video-x') == ['en']
    assert save(Ydl(), None, tmp_path / 'video-x') == []
    assert [p.name for p in tmp_path.iterdir()] == ['video-x.en.srt']


def test_subtitles_follow_the_video(tmp_path, tiny_mp4):
    f = staged(tmp_path, tiny_mp4, VID)
    f.with_name(f'{f.stem}.fr.srt').write_text(SRT)
    org = VideoOrganizer(tmp_path / 'videos')
    assert org.organize(f, {'artist': 'C', 'title': 'v1.5 fin', 'video': VID})['success']
    assert sorted(p.name for p in (tmp_path / 'videos' / 'C').iterdir()) == [
        'v1.5 fin.fr.srt', 'v1.5 fin.jpg', 'v1.5 fin.mp4']
    assert not list(tmp_path.glob('video-*'))
