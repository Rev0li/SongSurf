"""
Flask route tests via test client — auth, library, path traversal, ZIP flow.
Covers: S-1, S-2, S-3, S-4, ST-1, ST-2, ST-3, ST-4, Z-3, Z-5, D-2/D-3/D-5, D-9.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'server'))

import pytest
from unittest.mock import patch

with patch('shutil.which', return_value=None):
    from core import config as core_config, progress as core_progress
    from core import queue as core_queue, worker as core_worker
    from routes.extension import _is_netscape_cookies
    from core import storage as core_storage, tags as core_tags
    from routes import admin as routes_admin, pages as routes_pages, zip as routes_zip

PROXY_SECRET = 'proxy-secret-for-tests'


@pytest.fixture(scope='module')
def flask_setup(tmp_path_factory):
    """Build the Flask app once with temp dirs. Returns (test_client, music_dir, temp_dir)."""
    music = tmp_path_factory.mktemp('music')
    temp  = tmp_path_factory.mktemp('temp')
    logs  = tmp_path_factory.mktemp('logs')
    cookies = tmp_path_factory.mktemp('cookies')
    state   = tmp_path_factory.mktemp('state')
    env_patch = {
        'SONGSURF_PROXY_SECRET': PROXY_SECRET,
        'DEV_MODE':           'false',
        'FLASK_SECRET_KEY':   'test-key',
        'YTDLP_COOKIES_DIR':  str(cookies),
        'SONGSURF_STATE_DIR': str(state),
    }

    with patch.dict(os.environ, env_patch):
        with patch('shutil.which', return_value=None):
            import app as app_mod
            # Override runtime directories after import
            core_config.BASE_MUSIC_DIR = music
            core_config.TEMP_DIR       = temp
            core_config.LOG_DIR        = logs
            core_config.COOKIES_DIR    = cookies
            core_queue.store          = core_queue.StateStore(state / 'songsurf.db')
            core_config.SONGSURF_PROXY_SECRET = PROXY_SECRET
            core_config.DEV_MODE = False
            app_mod.app.config['TESTING'] = True

            with app_mod.app.test_client() as c:
                yield c, music, temp, app_mod


def uid_for(sub):
    """UUID du portail factice, stable par pseudo (= nom du dossier utilisateur)."""
    return f'uid-0000-{sub}'


USER_DIR  = uid_for('user-abc')    # dossier de auth_headers() par défaut
ADMIN_DIR = uid_for('admin-xyz')   # dossier de admin_headers() par défaut


def auth_headers(role='member', sub='user-abc', uid=None):
    """Headers Caddy sends after the portal gate (forward_auth + proof)."""
    return {
        'X-Proxy-Token': PROXY_SECRET,
        'X-User-Name':   sub,
        'X-User-Role':   role,
        'X-User-Id':     uid if uid is not None else uid_for(sub),
    }


def admin_headers(sub='admin-xyz'):
    return auth_headers(role='admin', sub=sub)


_NETSCAPE = ('# Netscape HTTP Cookie File\n'
             '.youtube.com\tTRUE\t/\tTRUE\t0\tSID\tvalue\n')


def give_cookies(app_mod, key=USER_DIR):
    """Écrit un fichier cookies pour la clé <key> (par défaut celle de auth_headers())."""
    f = core_config.COOKIES_DIR / f'{key}.txt'
    f.write_text(_NETSCAPE)
    return f


# ── S-1: No X-Proxy-Token → rejected ─────────────────────────────────────────

def test_s1_no_proxy_token_rejected(flask_setup):
    c, *_ = flask_setup
    r = c.get('/api/me')
    assert r.status_code == 401


# ── S-2: Wrong X-Proxy-Token → rejected ──────────────────────────────────────

def test_s2_wrong_token_rejected(flask_setup):
    c, *_ = flask_setup
    r = c.get('/api/me', headers={**auth_headers(), 'X-Proxy-Token': 'wrong-secret'})
    assert r.status_code == 401


# ── S-3: Valid headers accepted, identity returned ────────────────────────────

def test_s3_valid_headers_accepted(flask_setup):
    c, *_ = flask_setup
    r = c.get('/api/me', headers=auth_headers(sub='user-test-123', role='member'))
    assert r.status_code == 200
    data = r.get_json()
    assert data['sub'] == 'user-test-123'
    assert data['role'] == 'member'


# ── S-4: Role injected with uppercase → normalized lowercase ──────────────────

def test_s4_role_lowercased(flask_setup):
    c, *_ = flask_setup
    r = c.get('/api/me', headers={**auth_headers(sub='admin-user'), 'X-User-Role': 'Admin'})
    assert r.status_code == 200
    assert r.get_json()['role'] == 'admin'


# ── SSF-03 : sans UUID du portail valide, pas de clé de stockage → refus ─────

def test_ssf03_missing_or_invalid_portal_id_rejected(flask_setup):
    c, *_ = flask_setup
    for uid in ('', '../../etc', 'court', 'a b c d e f g h'):
        r = c.get('/api/me', headers={**auth_headers(), 'X-User-Id': uid,
                                      'Accept': 'application/json'})
        assert r.status_code == 401, uid


def test_version(flask_setup):
    # Un seul numéro pour le serveur et le site (SSF-08)
    import json
    from pathlib import Path
    from core import config
    c, *_ = flask_setup
    package = Path(__file__).resolve().parent.parent / 'frontend' / 'package.json'
    assert json.loads(package.read_text())['version'] == config.VERSION
    assert c.get('/ping').get_json()['version'] == config.VERSION
    assert c.get('/api/me', headers=auth_headers()).get_json()['version'] == config.VERSION


# ── /ping: no auth required ───────────────────────────────────────────────────

def test_ping_no_auth(flask_setup):
    c, *_ = flask_setup
    r = c.get('/ping')
    assert r.status_code == 200


# ── Static assets from build root (fonts, help images) served without auth ────

def test_static_root_assets_served_no_auth(flask_setup, tmp_path):
    c, _m, _t, app_mod = flask_setup
    build = tmp_path / 'build'
    (build / 'help').mkdir(parents=True)
    (build / 'help' / 'download-1.png').write_bytes(b'\x89PNG\r\n\x1a\n fake')
    with patch.object(routes_pages, '_FRONTEND_BUILD', build.resolve()):
        # Real file → served, no auth needed
        r = c.get('/help/download-1.png')
        assert r.status_code == 200
        assert r.data.startswith(b'\x89PNG')
        # Unknown path → 404 (not the SPA, not a 500)
        assert c.get('/help/nope.png').status_code == 404


def test_static_root_assets_no_traversal(flask_setup, tmp_path):
    c, _m, _t, app_mod = flask_setup
    build = tmp_path / 'build2'
    build.mkdir()
    (tmp_path / 'secret.txt').write_text('nope')
    with patch.object(routes_pages, '_FRONTEND_BUILD', build.resolve()):
        r = c.get('/%2e%2e/secret.txt')
        assert r.status_code in (400, 404)


# ── /api/status shape ─────────────────────────────────────────────────────────

def test_status_returns_expected_shape(flask_setup):
    c, *_ = flask_setup
    r = c.get('/api/status', headers=auth_headers())
    assert r.status_code == 200
    data = r.get_json()
    assert 'in_progress' in data
    assert 'queue_size' in data
    assert 'batch_active' in data


# ── ST-3: Per-user library isolation ─────────────────────────────────────────

def test_st3_user_isolation(flask_setup):
    c, music, *_ = flask_setup
    for sub in ('user-a', 'user-b'):
        song = music / uid_for(sub) / f'Art-{sub}' / 'Alb' / 'song.mp3'
        song.parent.mkdir(parents=True, exist_ok=True)
        song.write_bytes(b'mp3')

    r_a = c.get('/api/library', headers=auth_headers(sub='user-a')).get_json()
    r_b = c.get('/api/library', headers=auth_headers(sub='user-b')).get_json()
    assert r_a['success'] and r_b['success']
    assert [a['name'] for a in r_a['artists']] == ['Art-user-a']
    assert [a['name'] for a in r_b['artists']] == ['Art-user-b']


# ── ST-4: Path traversal blocked ─────────────────────────────────────────────

def test_st4_path_traversal_move_song(flask_setup):
    c, *_ = flask_setup
    r = c.post('/api/library/move',
               json={'source': '../../etc/passwd', 'target_folder': 'Artist/Album'},
               headers=auth_headers())
    assert r.status_code in (400, 404)


def test_st4_path_traversal_move_folder(flask_setup):
    c, *_ = flask_setup
    r = c.post('/api/library/move-folder',
               json={'folder_path': '../../../etc', 'new_parent': 'Artist'},
               headers=auth_headers())
    assert r.status_code in (400, 404)


# ── D-2 / D-3 / D-5: URL validation at /api/extract ─────────────────────────

def test_d2_http_url_rejected(flask_setup):
    c, *_ = flask_setup
    r = c.post('/api/extract',
               json={'url': 'http://youtube.com/watch?v=abc'},
               headers=auth_headers(), content_type='application/json')
    assert r.status_code == 400


def test_d3_non_youtube_rejected(flask_setup):
    c, *_ = flask_setup
    r = c.post('/api/extract',
               json={'url': 'https://vimeo.com/123456'},
               headers=auth_headers(), content_type='application/json')
    assert r.status_code == 400


def test_d5_empty_url_rejected(flask_setup):
    c, *_ = flask_setup
    r = c.post('/api/extract',
               json={'url': ''},
               headers=auth_headers(), content_type='application/json')
    assert r.status_code == 400


# ── Z-3: ZIP download without prior prepare → 404 ────────────────────────────

def test_z3_download_zip_without_prepare(flask_setup):
    c, *_ = flask_setup
    r = c.get('/api/download-zip',
              headers=auth_headers(sub='fresh-user-no-zip-at-all'))
    assert r.status_code == 404


# ── D-9: la file serveur empile même si un download est en cours ──────────────
# (correction du bug « ça bloque si on n'est pas sur la page Téléchargement » :
#  le worker draine séquentiellement, donc on accepte d'empiler.)

def test_d9_accepts_download_while_in_progress(flask_setup):
    c, _, _, app_mod = flask_setup
    give_cookies(app_mod)
    original = core_queue.download_status['in_progress']
    try:
        core_queue.download_status['in_progress'] = True
        r = c.post('/api/download',
                   json={'url': 'https://www.youtube.com/watch?v=abc',
                         'title': 'T', 'artist': 'A', 'album': 'B'},
                   headers=auth_headers(),
                   content_type='application/json')
        assert r.status_code == 200
        assert r.get_json()['success'] is True
    finally:
        core_queue.download_status['in_progress'] = original
        _drain_queue(app_mod)   # ne pas polluer les autres tests


def test_d9_rejects_when_queue_full(flask_setup):
    c, _, _, app_mod = flask_setup
    give_cookies(app_mod)
    try:
        # Sature les jobs de l'utilisateur jusqu'à MAX_PENDING_JOBS
        for _ in range(core_queue.MAX_PENDING_JOBS):
            core_queue.store.enqueue_job(USER_DIR, [{'url': 'u'}])
        body = {'url': 'https://www.youtube.com/watch?v=abc', 'title': 'T', 'artist': 'A', 'album': 'B'}
        r = c.post('/api/download', json=body, headers=auth_headers(),
                   content_type='application/json')
        assert r.status_code == 429
        # La limite est par utilisateur : un autre membre peut encore empiler
        give_cookies(app_mod, uid_for('other-member'))
        r = c.post('/api/download', json=body, headers=auth_headers(sub='other-member'),
                   content_type='application/json')
        assert r.status_code == 200
    finally:
        _drain_queue(app_mod)


# ── Cookies / vidéos restreintes par âge (bug 5) ──────────────────────────────

def test_cookie_error_detection_and_friendly_message(flask_setup):
    _, _, _, app_mod = flask_setup
    yt_err = ("ERROR: [youtube] HocWhDnvyhA: Sign in to confirm your age. "
              "This video may be inappropriate for some users. Use --cookies-from-browser")
    assert core_worker._is_cookie_error(yt_err) is True
    friendly = core_worker._friendly_download_error(yt_err)
    assert 'cookies' in friendly.lower()
    assert friendly != yt_err  # message reformulé, pas l'erreur brute


def test_interrupted_download_message_is_readable():
    msg = core_worker._friendly_download_error('ERROR: unable to download video data: HTTP Error 403: Forbidden')
    assert 'refusé' in msg and '403' not in msg


def test_non_cookie_error_passes_through(flask_setup):
    _, _, _, app_mod = flask_setup
    other = 'HTTP Error 404: Not Found'
    assert core_worker._is_cookie_error(other) is False
    assert core_worker._friendly_download_error(other) == other


# ── _user_music_dir path traversal guard ─────────────────────────────────────

def test_user_music_dir_rejects_invalid_uid(flask_setup):
    _, _, _, app_mod = flask_setup
    for bad in ('../../etc/passwd', '..', '', 'short', 'a/b-cdefghij', 'x' * 65):
        with pytest.raises(ValueError, match='invalide'):
            core_storage._user_music_dir({'sub': 'x', 'uid': bad})


# ── Album tracks + renumber (mode « Numéroter les pistes ») ───────────────────

def _make_tagged_mp3(path, title=None, track=None):
    """Fichier factice avec un vrai tag ID3 (lisible par library_audit._read_tags)."""
    from mutagen.id3 import ID3, TIT2, TRCK
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'\x00' * 64)
    id3 = ID3()
    if title: id3['TIT2'] = TIT2(encoding=3, text=title)
    if track: id3['TRCK'] = TRCK(encoding=3, text=track)
    id3.save(path)


def test_album_tracks_returns_titles_and_trck(flask_setup):
    c, music, *_ = flask_setup
    # member user@test.com → pseudo 'user'
    album = music / USER_DIR / 'Artist' / 'AlbumTL'
    _make_tagged_mp3(album / 'b.mp3', title='Bee', track='2/2')
    _make_tagged_mp3(album / 'a.mp3', title='Aye')

    r = c.get('/api/library/album-tracks?folder_path=Artist/AlbumTL',
              headers=auth_headers())
    assert r.status_code == 200
    data = r.get_json()
    assert data['tracks'] == [
        {'path': 'Artist/AlbumTL/a.mp3', 'name': 'a.mp3', 'title': 'Aye', 'track_number': '',
         'artists': [], 'year': '', 'genres': []},
        {'path': 'Artist/AlbumTL/b.mp3', 'name': 'b.mp3', 'title': 'Bee', 'track_number': '2/2',
         'artists': [], 'year': '', 'genres': []},
    ]


def test_renumber_album_writes_in_order(flask_setup):
    c, music, _, app_mod = flask_setup
    album = music / ADMIN_DIR / 'Artist' / 'AlbumRN'
    _make_tagged_mp3(album / 'a.mp3')
    _make_tagged_mp3(album / 'b.mp3')

    with patch.object(routes_admin, '_write_song_tags') as mock_write:
        r = c.post('/api/library/renumber-album',
                   json={'folder_path': 'Artist/AlbumRN',
                         'paths': ['Artist/AlbumRN/b.mp3', 'Artist/AlbumRN/a.mp3']},
                   headers=admin_headers(),
                   content_type='application/json')
    assert r.status_code == 200
    assert r.get_json() == {'success': True, 'total': 2}
    written = [(call.args[0].name, call.args[1]) for call in mock_write.call_args_list]
    assert written == [('b.mp3', {'track_number': '1/2'}),
                       ('a.mp3', {'track_number': '2/2'})]


def test_renumber_album_rejects_partial_paths(flask_setup):
    c, music, _, app_mod = flask_setup
    album = music / ADMIN_DIR / 'Artist' / 'AlbumPart'
    _make_tagged_mp3(album / 'a.mp3')
    _make_tagged_mp3(album / 'b.mp3')

    with patch.object(routes_admin, '_write_song_tags') as mock_write:
        r = c.post('/api/library/renumber-album',
                   json={'folder_path': 'Artist/AlbumPart',
                         'paths': ['Artist/AlbumPart/a.mp3']},  # b.mp3 manquant
                   headers=admin_headers(),
                   content_type='application/json')
    assert r.status_code == 400
    mock_write.assert_not_called()


def test_renumber_album_rejects_foreign_path(flask_setup):
    c, music, _, app_mod = flask_setup
    album = music / ADMIN_DIR / 'Artist' / 'AlbumFor'
    _make_tagged_mp3(album / 'a.mp3')
    _make_tagged_mp3(music / ADMIN_DIR / 'Artist' / 'Autre' / 'x.mp3')

    r = c.post('/api/library/renumber-album',
               json={'folder_path': 'Artist/AlbumFor',
                     'paths': ['Artist/AlbumFor/a.mp3', 'Artist/Autre/x.mp3']},
               headers=admin_headers(),
               content_type='application/json')
    assert r.status_code == 400


# ── Genre artiste (TCON réécrit sur tous les albums) ─────────────────────────

def _make_real_mp3(path):
    """MP3 minimal avec de vraies frames MPEG : mutagen.MP3() doit pouvoir l'ouvrir
    (contrairement à _make_tagged_mp3, réservé aux routes qui ne lisent que l'ID3)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    frame = b'\xff\xfb\x90\x00' + b'\x00' * 413  # MPEG-1 Layer III 128kbps 44.1kHz
    path.write_bytes(frame * 4)


def test_set_artist_genre_writes_all_albums(flask_setup):
    c, music, _, app_mod = flask_setup
    artist = music / ADMIN_DIR / 'ArtistG'
    _make_real_mp3(artist / 'Al1' / 'a.mp3')
    _make_real_mp3(artist / 'Al1' / 'b.mp3')
    _make_real_mp3(artist / 'Al2' / 'c.mp3')
    (artist / 'Al1' / 'cover.jpg').write_bytes(b'x')  # ignoré (pas un MP3)

    r = c.post('/api/library/set-artist-genre',
               json={'folder_path': 'ArtistG', 'genre': 'Rock; Pop'},
               headers=admin_headers(),
               content_type='application/json')
    assert r.status_code == 200
    data = r.get_json()
    assert data['updated'] == 3 and data['errors'] == []

    from mutagen.id3 import ID3
    for rel in ('Al1/a.mp3', 'Al1/b.mp3', 'Al2/c.mp3'):
        assert [str(t) for t in ID3(artist / rel)['TCON'].text] == ['Rock', 'Pop']


def test_set_artist_genre_requires_genre(flask_setup):
    c, music, _, app_mod = flask_setup
    _make_tagged_mp3(music / ADMIN_DIR / 'ArtistGE' / 'Al' / 'a.mp3')

    r = c.post('/api/library/set-artist-genre',
               json={'folder_path': 'ArtistGE', 'genre': '  '},
               headers=admin_headers(),
               content_type='application/json')
    assert r.status_code == 400


def test_set_artist_genre_rejects_music_root_and_escape(flask_setup):
    c, *_ = flask_setup
    for bad in ('.', '../autre'):
        r = c.post('/api/library/set-artist-genre',
                   json={'folder_path': bad, 'genre': 'Rock'},
                   headers=admin_headers(),
                   content_type='application/json')
        assert r.status_code == 400, bad


def test_me_returns_pseudo(flask_setup):
    c, *_ = flask_setup
    r = c.get('/api/me', headers=auth_headers(sub='Oliver.K', uid='3f2a9c1e-7b4d-4e8a-9c2f-1a2b3c4d5e6f'))
    assert r.get_json()['pseudo'] == 'Oliver.K'   # pseudo exact, plus de dérivation
    assert r.get_json()['uid'] == '3f2a9c1e-7b4d-4e8a-9c2f-1a2b3c4d5e6f'
    r = c.get('/api/me', headers=admin_headers())
    assert r.get_json()['pseudo'] == 'admin-xyz'


def test_me_returns_portal_address(flask_setup, monkeypatch):
    # Barre commune (SSF-21) : liens du menu et avatar pointent vers le portail
    from core import config
    monkeypatch.setattr(config, 'REVAUTH_HOME_URL', 'https://portail.example/home/friend')
    c, *_ = flask_setup
    assert c.get('/api/me', headers=auth_headers()).get_json()['home_url'] == 'https://portail.example/home/friend'


def test_album_status_counts_missing_tags(flask_setup):
    from mutagen.id3 import ID3, TCON, TDRC
    c, music, *_ = flask_setup
    artist = music / USER_DIR / 'ArtistST'
    _make_tagged_mp3(artist / 'Complet' / 'a.mp3', title='A', track='1/1')
    f = artist / 'Complet' / 'a.mp3'
    id3 = ID3(f)
    id3['TCON'] = TCON(encoding=3, text=['Rap'])
    id3['TDRC'] = TDRC(encoding=3, text='2016')
    id3.save(f)
    _make_tagged_mp3(artist / 'Trous' / 'b.mp3', title='B')  # ni genre, ni année, ni TRCK

    r = c.get('/api/library/album-status?folder_path=ArtistST',
              headers=auth_headers())
    assert r.status_code == 200
    albums = {a['name']: a for a in r.get_json()['albums']}
    assert albums['Complet']['complete'] is True
    assert albums['Trous']['complete'] is False
    assert albums['Trous']['missing'] == {'genre': 1, 'year': 1, 'track_number': 1}


def test_ssf13_expert_tools_admin_only(flask_setup):
    """SSF-13 : audit iTunes, numérotation et genre de l'artiste = mode expert,
    réservé à l'admin (403 pour un membre, rien n'est écrit)."""
    c, music, _, app_mod = flask_setup
    _make_tagged_mp3(music / USER_DIR / 'ArtistEx' / 'Al' / 'a.mp3')
    member = auth_headers(role='member')
    with patch.object(routes_admin, '_write_song_tags') as mock_write:
        calls = [
            c.get('/api/library/audit/artist?path=ArtistEx', headers=member),
            c.post('/api/library/audit/apply', json={'changes': [
                {'path': 'ArtistEx/Al/a.mp3', 'field': 'year', 'value': '2001'}]}, headers=member),
            c.post('/api/library/renumber-album', json={
                'folder_path': 'ArtistEx/Al', 'paths': ['ArtistEx/Al/a.mp3']}, headers=member),
            c.post('/api/library/set-artist-genre', json={
                'folder_path': 'ArtistEx', 'genre': 'Rock'}, headers=member),
        ]
    assert [r.status_code for r in calls] == [403] * 4
    assert all(r.get_json()['code'] == 'admin_only' for r in calls)
    mock_write.assert_not_called()
    # L'admin, lui, passe (404 : artiste absent de sa bibliothèque ; apply vide → 200)
    assert c.get('/api/library/audit/artist?path=Nope', headers=admin_headers()).status_code == 404
    assert c.post('/api/library/audit/apply', json={'changes': []},
                  headers=admin_headers()).status_code == 200


# ── SSF-13 : déplacement (tags), album entier, « À remplir », suppression ───

def _tags(path):
    from mutagen.id3 import ID3
    id3 = ID3(path)
    return {k: [str(v) for v in id3[k].text] for k in ('TPE1', 'TPE2', 'TALB', 'TDRC', 'TCON') if k in id3}


def _real_mp3_with(path, **frames):
    from mutagen.id3 import ID3
    import mutagen.id3 as m
    _make_real_mp3(path)
    id3 = ID3()
    for key, text in frames.items():
        id3[key] = getattr(m, key)(encoding=3, text=text)
    id3.save(path)


def test_ssf13_retarget_artists_keeps_featurings(flask_setup):
    *_, app_mod = flask_setup
    f = core_tags._retarget_artists
    assert f(['A', 'Feat'], 'A', 'B') == ['B', 'Feat']
    assert f(['A', 'Feat'], 'A', 'A') == ['A', 'Feat']            # même artiste : inchangé
    assert f(['Feat', 'A'], 'A', 'B') == ['Feat', 'B']             # ancien artiste remplacé là où il est
    assert f(['X', 'Feat'], 'A', 'B') == ['B', 'Feat']             # absent → le premier
    assert f(['B', 'A'], 'A', 'B') == ['B']                        # dédoublonné
    assert f([], 'A', 'B') == ['B']


def test_ssf13_move_song_keeps_featurings_and_sets_album_artist(flask_setup):
    c, music, *_ = flask_setup
    root = music / USER_DIR
    _real_mp3_with(root / 'Orel' / 'Al1' / 's.mp3', TPE1=['Orel', 'Stromae'], TPE2='Orel', TALB='Al1')
    (root / 'Justice' / 'Cross').mkdir(parents=True)
    r = c.post('/api/library/move', json={'source': 'Orel/Al1/s.mp3', 'target_folder': 'Justice/Cross'},
               headers=auth_headers())
    assert r.status_code == 200
    tags = _tags(root / 'Justice' / 'Cross' / 's.mp3')
    assert tags['TPE1'] == ['Justice', 'Stromae']
    assert tags['TPE2'] == ['Justice'] and tags['TALB'] == ['Cross']


def test_ssf13_move_song_same_artist_keeps_tpe1(flask_setup):
    c, music, *_ = flask_setup
    root = music / USER_DIR
    _real_mp3_with(root / 'Daft' / 'Disc' / 's.mp3', TPE1=['Pharrell', 'Daft'], TALB='Disc')
    (root / 'Daft' / 'RAM').mkdir(parents=True)
    r = c.post('/api/library/move', json={'source': 'Daft/Disc/s.mp3', 'target_folder': 'Daft/RAM'},
               headers=auth_headers())
    assert r.status_code == 200
    tags = _tags(root / 'Daft' / 'RAM' / 's.mp3')
    assert tags['TPE1'] == ['Pharrell', 'Daft'] and tags['TALB'] == ['RAM'] and tags['TPE2'] == ['Daft']


def test_ssf13_move_folder_retargets_artist(flask_setup):
    c, music, *_ = flask_setup
    root = music / USER_DIR
    _real_mp3_with(root / 'Old' / 'Alb' / 's.mp3', TPE1=['Old', 'Guest'], TPE2='Old', TALB='Alb')
    (root / 'New').mkdir(parents=True)
    _real_mp3_with(root / 'New' / 'Other' / 'x.mp3', TPE1='New')
    r = c.post('/api/library/move-folder', json={'folder_path': 'Old/Alb', 'new_parent': 'New'},
               headers=auth_headers())
    assert r.status_code == 200
    tags = _tags(root / 'New' / 'Alb' / 's.mp3')
    assert tags['TPE1'] == ['New', 'Guest'] and tags['TPE2'] == ['New']


def test_ssf13_album_tags_save_writes_all_and_renames(flask_setup):
    c, music, *_ = flask_setup
    root = music / USER_DIR
    for n in ('a', 'b'):
        _real_mp3_with(root / 'ArtAT' / 'Old name' / f'{n}.mp3', TALB='Old name')
    r = c.post('/api/library/album-tags/save', headers=auth_headers(), json={
        'folder_path': 'ArtAT/Old name', 'album': 'New: name', 'year': '2017', 'genre': 'Hip-Hop/Rap; French Rap'})
    assert r.status_code == 200, r.get_json()
    data = r.get_json()
    assert data['path'] == 'ArtAT/New name' and data['updated'] == 2 and data['errors'] == []
    assert not (root / 'ArtAT' / 'Old name').exists()
    for n in ('a', 'b'):
        tags = _tags(root / 'ArtAT' / 'New name' / f'{n}.mp3')
        assert tags['TALB'] == ['New name'] and tags['TDRC'] == ['2017']
        assert tags['TCON'] == ['Hip-Hop/Rap', 'French Rap']


def test_ssf13_album_tags_save_partial_and_errors(flask_setup):
    c, music, *_ = flask_setup
    root = music / USER_DIR
    _real_mp3_with(root / 'ArtAP' / 'Al' / 'a.mp3', TALB='Al', TCON='Rock')
    (root / 'ArtAP' / 'Taken').mkdir()
    h = auth_headers()
    # Année seule : genre et nom inchangés
    r = c.post('/api/library/album-tags/save', headers=h, json={'folder_path': 'ArtAP/Al', 'year': '1999'})
    assert r.status_code == 200 and r.get_json()['path'] == 'ArtAP/Al'
    assert _tags(root / 'ArtAP' / 'Al' / 'a.mp3')['TCON'] == ['Rock']
    assert c.post('/api/library/album-tags/save', headers=h,
                  json={'folder_path': 'ArtAP/Al', 'year': '99'}).status_code == 400
    r = c.post('/api/library/album-tags/save', headers=h, json={'folder_path': 'ArtAP/Al', 'album': 'Taken'})
    assert r.status_code == 409 and r.get_json()['code'] == 'album_exists'
    for bad in ('ArtAP', '.', '../x'):   # dossier artiste, racine, évasion
        assert c.post('/api/library/album-tags/save', headers=h,
                      json={'folder_path': bad, 'year': '2000'}).status_code == 400, bad
    assert c.post('/api/library/album-tags/save', headers=h,
                  json={'folder_path': 'ArtAP/Al', 'album': ' / '}).status_code == 400


def test_ssf13_todo_lists_incomplete_albums(flask_setup):
    c, *_ = flask_setup
    other = auth_headers(sub='todo-user')
    music = flask_setup[1] / uid_for('todo-user')
    _make_tagged_mp3(music / 'Art' / 'Complet' / 'a.mp3', title='A', track='1/1')
    from mutagen.id3 import ID3, TCON, TDRC
    f = music / 'Art' / 'Complet' / 'a.mp3'
    id3 = ID3(f); id3['TCON'] = TCON(encoding=3, text=['Pop']); id3['TDRC'] = TDRC(encoding=3, text='2001'); id3.save(f)
    _make_tagged_mp3(music / 'Art' / 'Trous' / 'b.mp3', title='B', track='1/1')
    r = c.get('/api/library/todo', headers=other)
    assert r.status_code == 200
    albums = r.get_json()['albums']
    assert [a['path'] for a in albums] == ['Art/Trous']
    assert albums[0]['artist'] == 'Art' and albums[0]['missing'] == {'genre': 1, 'year': 1, 'track_number': 0}
    # Le cache suit les écritures : une fois complété, l'album disparaît de la liste
    f = music / 'Art' / 'Trous' / 'b.mp3'
    id3 = ID3(f); id3['TCON'] = TCON(encoding=3, text=['Pop']); id3['TDRC'] = TDRC(encoding=3, text='2001'); id3.save(f)
    import os, time
    os.utime(f, ns=(time.time_ns(), time.time_ns() + 10_000_000))
    assert c.get('/api/library/todo', headers=other).get_json()['albums'] == []


def test_ssf13_delete_song_admin_only_and_cleans_empty_album(flask_setup):
    c, music, _, app_mod = flask_setup
    _make_tagged_mp3(music / USER_DIR / 'ArtDS' / 'Al' / 'a.mp3')
    assert c.post('/api/library/delete-song', json={'path': 'ArtDS/Al/a.mp3'},
                  headers=auth_headers()).status_code == 403
    assert (music / USER_DIR / 'ArtDS' / 'Al' / 'a.mp3').exists()

    root = music / ADMIN_DIR
    _make_tagged_mp3(root / 'ArtDS' / 'Al' / 'a.mp3')
    _make_tagged_mp3(root / 'ArtDS' / 'Al' / 'b.mp3')
    (root / 'ArtDS' / 'Al' / 'cover.jpg').write_bytes(b'x')
    r = c.post('/api/library/delete-song', json={'path': 'ArtDS/Al/a.mp3'}, headers=admin_headers())
    assert r.get_json() == {'success': True, 'removed_album': False}
    r = c.post('/api/library/delete-song', json={'path': 'ArtDS/Al/b.mp3'}, headers=admin_headers())
    assert r.get_json() == {'success': True, 'removed_album': True}
    assert not (root / 'ArtDS').exists()   # album (pochette comprise) puis artiste vide retirés
    for bad in ('../x.mp3', 'ArtDS/Al/nope.mp3'):
        assert c.post('/api/library/delete-song', json={'path': bad},
                      headers=admin_headers()).status_code in (400, 404), bad


# ── Suppression de dossier (admin) ────────────────────────────────────────────

def test_delete_folder_requires_admin(flask_setup):
    c, *_ = flask_setup
    r = c.post('/api/library/delete-folder',
               json={'folder_path': 'Artist/Album'},
               headers=auth_headers(role='member'),
               content_type='application/json')
    assert r.status_code == 403


def test_delete_album_folder_and_empty_parent(flask_setup):
    c, music, *_ = flask_setup
    album = music / ADMIN_DIR / 'ArtistDel' / 'AlbumDel'
    album.mkdir(parents=True)
    (album / 'a.mp3').write_bytes(b'mp3')
    (album / 'b.mp3').write_bytes(b'mp3')
    (album / 'cover.jpg').write_bytes(b'jpg')

    r = c.post('/api/library/delete-folder',
               json={'folder_path': 'ArtistDel/AlbumDel'},
               headers=admin_headers(),
               content_type='application/json')
    assert r.status_code == 200
    assert r.get_json()['deleted_songs'] == 2
    assert not album.exists()
    # Dernier album → le dossier artiste vide est retiré aussi
    assert not (music / ADMIN_DIR / 'ArtistDel').exists()


def test_delete_artist_folder_keeps_siblings(flask_setup):
    c, music, *_ = flask_setup
    artist = music / ADMIN_DIR / 'ArtistDel2'
    (artist / 'Album1').mkdir(parents=True)
    (artist / 'Album1' / 'a.mp3').write_bytes(b'mp3')
    other = music / ADMIN_DIR / 'ArtistKeep'
    other.mkdir(parents=True)

    r = c.post('/api/library/delete-folder',
               json={'folder_path': 'ArtistDel2'},
               headers=admin_headers(),
               content_type='application/json')
    assert r.status_code == 200
    assert not artist.exists()
    assert other.exists()


def test_delete_folder_rejects_root_and_traversal(flask_setup):
    c, music, *_ = flask_setup
    (music / ADMIN_DIR).mkdir(exist_ok=True)
    # Racine de la bibliothèque
    r = c.post('/api/library/delete-folder',
               json={'folder_path': ''},
               headers=admin_headers(), content_type='application/json')
    assert r.status_code == 400
    r = c.post('/api/library/delete-folder',
               json={'folder_path': '.'},
               headers=admin_headers(), content_type='application/json')
    assert r.status_code == 400
    # Traversal hors bibliothèque
    r = c.post('/api/library/delete-folder',
               json={'folder_path': '../../etc'},
               headers=admin_headers(), content_type='application/json')
    assert r.status_code in (400, 404)


def test_delete_folder_missing_dir_404(flask_setup):
    c, *_ = flask_setup
    r = c.post('/api/library/delete-folder',
               json={'folder_path': 'NopeArtist/NopeAlbum'},
               headers=admin_headers(), content_type='application/json')
    assert r.status_code == 404


# ── Images: cache HTTP + persistance de l'extraction APIC ────────────────────
# Les URLs d'images sont versionnées côté frontend (?t=<version>) : le serveur
# doit renvoyer un Cache-Control pour que le navigateur garde les pochettes.

def _tiny_png_bytes():
    from PIL import Image
    import io as _io
    buf = _io.BytesIO()
    Image.new('RGB', (4, 4), (200, 30, 30)).save(buf, format='PNG')
    return buf.getvalue()


def test_folder_cover_file_served_with_cache_header(flask_setup):
    c, music, *_ = flask_setup
    album = music / USER_DIR / 'ArtistC' / 'AlbumFile'
    album.mkdir(parents=True)
    (album / 'cover.jpg').write_bytes(b'\xff\xd8\xff\xdbjpegdata')

    r = c.get('/api/library/folder-cover?folder_path=ArtistC/AlbumFile',
              headers=auth_headers())
    assert r.status_code == 200
    assert r.headers['Cache-Control'] == 'private, max-age=86400'


def test_folder_cover_apic_extraction_persists_cover_jpg(flask_setup):
    c, music, *_ = flask_setup
    album = music / USER_DIR / 'ArtistC' / 'AlbumApic'
    _make_real_mp3(album / 'a.mp3')
    from mutagen.id3 import ID3, APIC
    id3 = ID3()
    id3['APIC'] = APIC(encoding=3, mime='image/png', type=3, desc='',
                       data=_tiny_png_bytes())
    id3.save(album / 'a.mp3')

    r = c.get('/api/library/folder-cover?folder_path=ArtistC/AlbumApic',
              headers=auth_headers())
    assert r.status_code == 200
    assert r.headers['Cache-Control'] == 'private, max-age=86400'
    assert r.data[:3] == b'\xff\xd8\xff'  # converti en JPEG
    # L'extraction est persistée : les requêtes suivantes servent le fichier
    # sans re-parser le MP3
    cover = album / 'cover.jpg'
    assert cover.exists() and cover.read_bytes()[:3] == b'\xff\xd8\xff'


def test_folder_cover_no_cover_still_204(flask_setup):
    c, music, *_ = flask_setup
    album = music / USER_DIR / 'ArtistC' / 'AlbumBare'
    _make_real_mp3(album / 'a.mp3')  # aucun APIC

    r = c.get('/api/library/folder-cover?folder_path=ArtistC/AlbumBare',
              headers=auth_headers())
    assert r.status_code == 204
    assert not (album / 'cover.jpg').exists()


def test_artist_picture_served_with_cache_header(flask_setup):
    c, music, *_ = flask_setup
    artist = music / USER_DIR / 'ArtistPic'
    artist.mkdir(parents=True)
    (artist / 'folder.jpg').write_bytes(b'\xff\xd8\xffjpeg')

    r = c.get('/api/library/artist-picture?folder_path=ArtistPic',
              headers=auth_headers())
    assert r.status_code == 200
    assert r.headers['Cache-Control'] == 'private, max-age=86400'


# ── SSF-01 : cookies par utilisateur, taille max, cloisonnement /api/status ───

def _drain_queue(app_mod):
    while (claimed := core_queue.store.claim_next()) is not None:
        core_queue.store.finish(claimed[0])
    with core_queue.queue_lock:
        core_queue.download_status.update(batch_active=False, batch_total=0, batch_done=0)


def test_ssf01_download_blocked_without_cookies(flask_setup):
    c, *_ = flask_setup
    for path, body in [
        ('/api/download', {'url': 'https://www.youtube.com/watch?v=abc', 'title': 'T'}),
        ('/api/download-playlist', {'playlist_metadata': {'songs': [{'url': 'https://youtu.be/abc', 'title': 't'}]}}),
        ('/api/queue-direct', {'url': 'https://music.youtube.com/watch?v=abc'}),
        ('/api/preview', {'url': 'https://music.youtube.com/watch?v=abc'}),
        ('/api/extract', {'url': 'https://music.youtube.com/watch?v=abc'}),
    ]:
        r = c.post(path, json=body, headers=auth_headers(sub='nocookie'))
        assert r.status_code == 403, path
        data = r.get_json()
        assert data['code'] == 'cookies_missing'
        assert 'extension' in data['error']


def test_ssf01_no_fallback_on_admin_cookies(flask_setup):
    c, _, _, app_mod = flask_setup
    give_cookies(app_mod, ADMIN_DIR)
    r = c.post('/api/download', json={'url': 'https://www.youtube.com/watch?v=abc'},
               headers=auth_headers(sub='member2'))
    assert r.status_code == 403


def test_ssf01_cookies_update_is_per_user(flask_setup):
    c, _, _, app_mod = flask_setup
    r = c.post('/api/cookies/update', json={'cookies': _NETSCAPE},
               headers=auth_headers(sub='alice'))
    assert r.status_code == 200
    data = r.get_json()
    assert data['pseudo'] == 'alice' and data['count'] == 1
    f = core_config.COOKIES_DIR / f"{uid_for('alice')}.txt"
    assert f.is_file()
    assert (f.stat().st_mode & 0o777) == 0o600
    # Un autre membre n'en profite pas
    assert not (core_config.COOKIES_DIR / f"{uid_for('bob')}.txt").exists()
    r = c.get('/api/status', headers=auth_headers(sub='bob'))
    assert r.get_json()['cookies_present'] is False
    r = c.get('/api/status', headers=auth_headers(sub='alice'))
    assert r.get_json()['cookies_present'] is True


def test_ssf01_cookies_update_rejects_bad_format(flask_setup):
    c, *_ = flask_setup
    r = c.post('/api/cookies/update', json={'cookies': 'not a cookie file'},
               headers=auth_headers(sub='carol'))
    assert r.status_code == 400


def test_ssf01_netscape_validation():
    assert _is_netscape_cookies(_NETSCAPE)
    assert _is_netscape_cookies('#HttpOnly_.youtube.com\tTRUE\t/\tTRUE\t0\tA\tb')
    assert not _is_netscape_cookies('# only comments\n')
    assert not _is_netscape_cookies('a\tb\tc')


def test_ssf01_request_too_large(flask_setup):
    c, _, _, app_mod = flask_setup
    big = 'x' * (app_mod.MAX_REQUEST_MB * 1024 * 1024 + 1)
    r = c.post('/api/cookies/update', data=big, headers={**auth_headers(), 'Content-Type': 'application/json'})
    assert r.status_code == 413
    assert '20 Mo' in r.get_json()['error']


def test_ssf01_status_isolated_between_members(flask_setup):
    c, _, _, app_mod = flask_setup
    alice_key = uid_for('alice')
    with core_queue.queue_lock:
        core_queue._last_completed_by_user[alice_key] = {'file_path': '/secret/alice.mp3', 'timestamp': 't1'}
        core_queue._last_error_by_user[alice_key] = {'error': 'boom', 'timestamp': 't2'}
        core_queue.download_status['current_download'] = {
            'url': 'u', 'metadata': {'title': 'Secret'}, 'user_key': alice_key, 'user_pseudo': 'alice'}
    try:
        bob = c.get('/api/status', headers=auth_headers(sub='bob')).get_json()
        assert bob['last_completed'] is None
        assert bob['last_error'] is None
        assert bob['current_download'] is None
        assert bob['is_mine'] is False
        assert bob['worker']['owner'] is None and bob['worker']['current'] is None

        alice = c.get('/api/status', headers=auth_headers(sub='alice')).get_json()
        assert alice['last_completed']['file_path'] == '/secret/alice.mp3'
        assert alice['last_error']['error'] == 'boom'
        assert alice['current_download']['metadata']['title'] == 'Secret'
        assert alice['is_mine'] is True
    finally:
        with core_queue.queue_lock:
            core_queue._last_completed_by_user.clear()
            core_queue._last_error_by_user.clear()
            core_queue.download_status['current_download'] = None


def test_ssf01_worker_uses_owner_cookies(flask_setup):
    _, music, _, app_mod = flask_setup
    f = give_cookies(app_mod, uid_for('dave'))
    item = {'url': 'https://www.youtube.com/watch?v=abc',
            'metadata': {'artist': 'A', 'album': 'B', 'title': 'T'},
            'user_key': uid_for('dave'), 'user_pseudo': 'dave', 'user_role': 'member'}
    with patch.object(core_queue.downloader, 'download',
                      return_value={'success': False, 'error': 'x'}) as dl:
        core_worker._process_song(item)
    assert dl.call_args.kwargs['cookiefile'] == str(f.resolve())
    assert core_queue._last_error_by_user[uid_for('dave')]['error'] == 'x'
    core_queue._last_error_by_user.clear()


def test_ssf01_worker_fails_cleanly_when_cookies_removed(flask_setup):
    _, _, _, app_mod = flask_setup
    item = {'url': 'https://www.youtube.com/watch?v=abc',
            'metadata': {'artist': 'A', 'album': 'B', 'title': 'T'},
            'user_key': uid_for('erin'), 'user_pseudo': 'erin', 'user_role': 'member'}
    with patch.object(core_queue.downloader, 'download') as dl:
        core_worker._process_song(item)
    dl.assert_not_called()
    assert 'Cookies YouTube manquants' in core_queue._last_error_by_user[uid_for('erin')]['error']
    core_queue._last_error_by_user.clear()


# ── SSF-02 : arrêt propre ─────────────────────────────────────────────────────

def test_ssf02_cleanup_temp_leftovers(flask_setup, tmp_path):
    _, _, _, app_mod = flask_setup
    for name in ('a.part', 'b.ytdl', 'c.temp.mp3', 'd.webm.part-Frag3', 'done.mp3'):
        (tmp_path / name).touch()
    with patch.object(core_queue.downloader, 'temp_dir', tmp_path):
        core_worker._cleanup_temp_leftovers()
    assert sorted(f.name for f in tmp_path.iterdir()) == ['done.mp3']


def test_ssf02_sigterm_removes_current_song_files_and_exits_0(flask_setup, tmp_path):
    _, _, _, app_mod = flask_setup
    meta = {'artist': 'Art', 'title': 'Song'}
    prefix = core_queue.downloader._temp_filename_from_metadata(meta)
    (tmp_path / f'{prefix}.webm.part').touch()
    (tmp_path / f'{prefix}.temp.mp3').touch()
    (tmp_path / 'Other - Track.mp3').touch()
    with core_queue.queue_lock:
        core_queue.download_status['current_download'] = {'metadata': meta, 'user_key': 'x'}
    try:
        with patch.object(core_queue.downloader, 'temp_dir', tmp_path):
            with pytest.raises(SystemExit) as exc:
                core_worker._on_sigterm(15, None)
        assert exc.value.code == 0
        assert [f.name for f in tmp_path.iterdir()] == ['Other - Track.mp3']
    finally:
        with core_queue.queue_lock:
            core_queue.download_status['current_download'] = None


def test_ssf02_sigterm_idle_exits_0(flask_setup):
    _, _, _, app_mod = flask_setup
    with pytest.raises(SystemExit) as exc:
        core_worker._on_sigterm(15, None)
    assert exc.value.code == 0


# ── SSF-10 : export ZIP désactivé pour la bibliothèque admin ──────────────────

def _wait_zip(c, headers, timeout=5.0):
    """Polling de /api/zip-status jusqu'à ready/error (la construction est en thread)."""
    import time
    deadline = time.time() + timeout
    while time.time() < deadline:
        data = c.get('/api/zip-status', headers=headers).get_json()
        if data['status'] in ('ready', 'error'):
            return data
        time.sleep(0.02)
    raise AssertionError('ZIP jamais prêt')


def test_ssf10_admin_zip_disabled(flask_setup):
    c, music, _, app_mod = flask_setup
    song = music / ADMIN_DIR / 'Artist' / 'Album' / 'Song.mp3'
    song.parent.mkdir(parents=True, exist_ok=True)
    song.write_bytes(b'ID3')
    try:
        r = c.post('/api/prepare-zip', headers=admin_headers())
        assert r.status_code == 403
        assert r.get_json()['code'] == 'zip_disabled'
        assert c.get('/api/download-zip', headers=admin_headers()).status_code == 403
        assert song.exists()
    finally:
        song.unlink(missing_ok=True)


def test_ssf10_zip_refused_on_admin_dir_whatever_the_role(flask_setup, tmp_path):
    # La règle porte aussi sur le dossier : même un ZIP déjà préparé ne vide jamais
    # un dossier protégé (ici simulé comme point de montage, cas de la bibliothèque admin).
    c, music, _, app_mod = flask_setup
    keep = music / ADMIN_DIR / 'keep.mp3'
    keep.parent.mkdir(parents=True, exist_ok=True)
    keep.write_bytes(b'ID3')
    stale_zip = tmp_path / 'stale.zip'
    stale_zip.write_bytes(b'PK')
    sub = 'member-ssf10'
    h = auth_headers(sub=sub)
    try:
        with patch.object(routes_zip, '_user_music_dir', return_value=keep.parent), \
             patch.object(routes_zip, '_is_mount_point', side_effect=lambda p: p == keep.parent.resolve()):
            assert c.post('/api/prepare-zip', headers=h).status_code == 403
            core_queue.store.zip_set(uid_for(sub), status='ready', zip_path=str(stale_zip), total=1)
            assert c.get('/api/download-zip', headers=h).status_code == 403
        assert keep.exists()
    finally:
        core_queue.store.zip_delete(uid_for(sub))
        keep.unlink(missing_ok=True)


def test_ssf10_member_zip_still_purges_member_library(flask_setup):
    c, music, _, app_mod = flask_setup
    h = auth_headers(sub='zipper')
    lib = music / uid_for('zipper')
    song = lib / 'Artist' / 'Album' / 'Song.mp3'
    song.parent.mkdir(parents=True, exist_ok=True)
    song.write_bytes(b'ID3')
    r = c.post('/api/prepare-zip', headers=h)
    assert r.status_code == 202 and r.get_json()['total'] == 1
    assert _wait_zip(c, h)['status'] == 'ready'
    r = c.get('/api/download-zip', headers=h)
    assert r.status_code == 200
    r.get_data()                     # consomme le stream → nettoyage post-export
    assert not lib.exists()
    assert c.get('/api/zip-status', headers=h).get_json()['status'] == 'idle'


# ── SSF-03 : file persistante round-robin, quota par utilisateur, worker, ZIP ──

def _queued_song(sub, title):
    return {'url': f'https://www.youtube.com/watch?v={title}',
            'metadata': {'artist': 'A', 'album': 'B', 'title': title},
            'user_key': uid_for(sub), 'user_pseudo': sub, 'user_role': 'member',
            'added_at': 't'}


def test_ssf03_worker_alternates_between_members(flask_setup):
    _, _, _, app_mod = flask_setup
    _drain_queue(app_mod)
    alice = {'uid': uid_for('alice'), 'sub': 'alice', 'role': 'member'}
    bob   = {'uid': uid_for('bob'),   'sub': 'bob',   'role': 'member'}
    core_queue._enqueue_job(alice, [_queued_song('alice', t) for t in ('a1', 'a2', 'a3')])
    core_queue._enqueue_job(bob,   [_queued_song('bob', 'b1')])
    seen = []
    with patch.object(core_worker, '_process_song', side_effect=lambda it: seen.append(it['metadata']['title'])):
        while core_worker._worker_step():
            pass
    assert seen == ['a1', 'b1', 'a2', 'a3']
    assert core_queue.store.pending_count() == 0
    _drain_queue(app_mod)


def test_ssf03_daily_quota_per_member_admin_unlimited(flask_setup):
    c, _, _, app_mod = flask_setup
    _drain_queue(app_mod)
    today = core_queue._today()
    for sub in ('quota-a', 'quota-b'):
        give_cookies(app_mod, uid_for(sub))
    give_cookies(app_mod, ADMIN_DIR)
    body = {'url': 'https://www.youtube.com/watch?v=abc', 'title': 'T', 'artist': 'A', 'album': 'B'}
    try:
        with patch.object(core_config, 'DAILY_DOWNLOAD_LIMIT', 2):
            core_queue.store.daily_increment(uid_for('quota-a'), today)
            core_queue.store.daily_increment(uid_for('quota-a'), today)
            core_queue.store.daily_increment(ADMIN_DIR, today)
            core_queue.store.daily_increment(ADMIN_DIR, today)
            r = c.post('/api/download', json=body, headers=auth_headers(sub='quota-a'))
            assert r.status_code == 429 and r.get_json()['code'] == 'daily_limit'
            r = c.post('/api/queue-direct', json={'url': body['url']}, headers=auth_headers(sub='quota-a'))
            assert r.status_code == 429                      # l'extension aussi
            assert c.post('/api/download', json=body, headers=auth_headers(sub='quota-b')).status_code == 200
            assert c.post('/api/download', json=body, headers=admin_headers()).status_code == 200
            st = c.get('/api/status', headers=auth_headers(sub='quota-a')).get_json()
            assert st['daily_count'] == 2 and st['daily_limit'] == 2
            assert c.get('/api/status', headers=admin_headers()).get_json()['daily_limit'] == 0
    finally:
        _drain_queue(app_mod)


def test_ssf03_status_tells_who_uses_the_worker(flask_setup):
    c, _, _, app_mod = flask_setup
    _drain_queue(app_mod)
    bob = {'uid': uid_for('bob'), 'sub': 'bob', 'role': 'member'}
    core_queue._enqueue_job(bob, [_queued_song('bob', 'b1')])
    with core_queue.queue_lock:
        core_queue.download_status['in_progress'] = True
        core_queue.download_status['current_download'] = {
            'url': 'u', 'metadata': {'artist': 'Art', 'title': 'Secret'},
            'user_key': uid_for('alice'), 'user_pseudo': 'alice'}
    try:
        with patch.object(core_queue.downloader, 'get_progress', return_value={'phase': 'downloading', 'percent': 10}):
            member = c.get('/api/status', headers=auth_headers(sub='bob')).get_json()
            admin  = c.get('/api/status', headers=admin_headers()).get_json()
            idle   = c.get('/api/status', headers=auth_headers(sub='carol')).get_json()
        # Membre : « un autre membre », le titre en cours + 0 titre avant le sien
        assert member['is_mine'] is False and member['current_download'] is None
        assert member['worker'] == {'songs_before_mine': 1, 'owner': None, 'current': None}
        assert [p['title'] for p in member['pending']] == ['b1']
        # Admin : pseudo + titre en cours
        assert admin['worker']['owner'] == 'alice'
        assert admin['worker']['current'] == {'artist': 'Art', 'title': 'Secret'}
        assert admin['current_download'] is None
        # Membre sans titre en file : rien à attendre
        assert idle['worker']['songs_before_mine'] is None and idle['pending'] == []
    finally:
        with core_queue.queue_lock:
            core_queue.download_status['in_progress'] = False
            core_queue.download_status['current_download'] = None
        _drain_queue(app_mod)


def test_ssf16_proof_without_identity_gets_nothing(flask_setup):
    # Plus de sonde du Watcher (SSF-16) : la preuve seule n'ouvre pas /api/status.
    c, *_ = flask_setup
    r = c.get('/api/status', headers={'X-Proxy-Token': PROXY_SECRET, 'Accept': 'application/json'})
    assert r.status_code == 401


def test_ssf03_owner_file_holds_pseudo(flask_setup):
    c, music, _, _ = flask_setup
    uid = '9b1d6c2e-0f4a-4c3b-8e7d-5a6b7c8d9e0f'
    c.get('/api/library', headers=auth_headers(sub='Zoe.M', uid=uid))
    owner = music / uid / '.owner'
    assert owner.read_text(encoding='utf-8') == 'Zoe.M\n'
    assert c.get('/api/library', headers=auth_headers(sub='Zoe.M', uid=uid)).get_json()['artists'] == []


def test_ssf03_zip_status_idle_when_ready_file_vanished(flask_setup, tmp_path):
    c, _, _, app_mod = flask_setup
    key = uid_for('ghost')
    core_queue.store.zip_set(key, status='ready', zip_path=str(tmp_path / 'gone.zip'), total=1)
    r = c.get('/api/zip-status', headers=auth_headers(sub='ghost')).get_json()
    assert r['status'] == 'idle'
    assert core_queue.store.zip_get(key) is None


def test_ssf03_zip_build_survives_as_ready(flask_setup):
    c, music, _, app_mod = flask_setup
    h = auth_headers(sub='keeper')
    song = music / uid_for('keeper') / 'Art' / 'Alb' / 'Song.mp3'
    song.parent.mkdir(parents=True, exist_ok=True)
    song.write_bytes(b'ID3')
    try:
        assert c.post('/api/prepare-zip', headers=h).status_code == 202
        ready = _wait_zip(c, h)
        assert ready['status'] == 'ready' and ready['count'] == 1
        assert ready['download_url'] == '/api/download-zip'
        assert 'zip_path' not in ready                    # jamais le chemin serveur
        # Un 2e prepare pendant que c'est prêt relance une construction propre
        assert c.post('/api/prepare-zip', headers=h).status_code == 202
        assert _wait_zip(c, h)['status'] == 'ready'
    finally:
        routes_zip._zip_path(uid_for('keeper')).unlink(missing_ok=True)
        core_queue.store.zip_delete(uid_for('keeper'))


def test_ssf03_progress_reset_when_a_song_starts(flask_setup):
    # Le titre précédent laisse « completed / 100 % » : si on passe en cours sans
    # remettre à zéro, /api/status annonce le nouveau titre fini (bond de la barre).
    _, _, _, app_mod = flask_setup
    give_cookies(app_mod, uid_for('prog'))
    core_queue.downloader.progress.phase = 'completed'
    core_queue.downloader.progress.percent = 100
    seen = {}

    def fake_download(*_a, **_k):
        seen.update(core_queue.downloader.get_progress())
        return {'success': False, 'error': 'stop'}

    with patch.object(core_queue.downloader, 'download', side_effect=fake_download):
        core_worker._process_song(_queued_song('prog', 'p1'))
    assert seen['phase'] == 'idle' and seen['percent'] == 0
    core_queue._last_error_by_user.clear()


# ── SSF-14 : export ZIP interrompu → bibliothèque conservée ───────────────────

def test_ssf14_interrupted_zip_keeps_library_and_ready_zip(flask_setup):
    import os as _os
    c, music, _, app_mod = flask_setup
    h = auth_headers(sub='mobile')
    lib = music / uid_for('mobile')
    song = lib / 'Art' / 'Alb' / 'Song.mp3'
    song.parent.mkdir(parents=True, exist_ok=True)
    song.write_bytes(_os.urandom(300_000))           # incompressible → plusieurs blocs de 64 Ko
    try:
        assert c.post('/api/prepare-zip', headers=h).status_code == 202
        assert _wait_zip(c, h)['status'] == 'ready'
        r = c.get('/api/download-zip', headers=h, buffered=False)
        assert r.status_code == 200
        next(iter(r.response))                         # un seul bloc reçu…
        r.close()                                      # … puis connexion coupée
        assert song.is_file()                          # bibliothèque intacte
        assert c.get('/api/zip-status', headers=h).get_json()['status'] == 'ready'
        # Nouvelle tentative complète : là seulement, la bibliothèque est vidée
        r = c.get('/api/download-zip', headers=h)
        r.get_data()
        assert not lib.exists()
    finally:
        routes_zip._zip_path(uid_for('mobile')).unlink(missing_ok=True)
        core_queue.store.zip_delete(uid_for('mobile'))


# ── Journal des téléchargements (admin) : limite, historique complet ─────────

def _write_dl_log(app_mod, n):
    lines = [f'2026-10-{(i % 28) + 1:02d} 12:00:00 | alice | Artiste {i % 3} | Album {i % 5} | Titre {i}'
             for i in range(n)]
    (core_config.LOG_DIR / 'downloads.log').write_text('\n'.join(lines) + '\n', encoding='utf-8')


def test_dl_logs_limit_all_returns_full_history(flask_setup):
    c, _, _, app_mod = flask_setup
    _write_dl_log(app_mod, 620)
    r = c.get('/api/admin/dl-logs?limit=all', headers=admin_headers())
    d = r.get_json()
    assert r.status_code == 200 and d['total'] == 620 and len(d['entries']) == 620
    assert d['entries'][0]['title'] == 'Titre 619'  # plus récent d'abord


def test_dl_logs_limit_capped_and_lenient(flask_setup):
    c, _, _, app_mod = flask_setup
    _write_dl_log(app_mod, 620)
    assert len(c.get('/api/admin/dl-logs?limit=9999', headers=admin_headers()).get_json()['entries']) == 500
    r = c.get('/api/admin/dl-logs?limit=abc', headers=admin_headers())
    assert r.status_code == 200 and len(r.get_json()['entries']) == 100


def test_dl_logs_admin_only(flask_setup):
    c, *_ = flask_setup
    assert c.get('/api/admin/dl-logs?limit=all', headers=auth_headers()).status_code == 403


def test_ssf13_spa_pages_served_with_auth(flask_setup, tmp_path):
    """/library et /metadata rendent l'appli (rechargement sur mobile), derrière l'auth."""
    c, _, _, app_mod = flask_setup
    build = tmp_path / 'build'
    build.mkdir()
    (build / 'index.html').write_text('<html>spa</html>')
    with patch.object(routes_pages, '_FRONTEND_BUILD', build):
        for route in ('/library', '/metadata'):
            r = c.get(route)                       # sans identité : jamais l'appli
            assert r.status_code == 401 and b'spa' not in r.data, route
            r = c.get(route, headers=auth_headers())
            assert r.status_code == 200 and b'spa' in r.data, route


def test_ssf13_song_percent_moves_smoothly_and_never_goes_back(flask_setup):
    _, _, _, app_mod = flask_setup
    sp = core_progress._song_percent
    # Conversion longue : l'avancement suit le temps au lieu de rester figé
    assert sp('converting', 50, 2, 20) == 30.0          # plancher de la conversion
    assert 40 < sp('converting', 50, 10, 20) < 50
    assert sp('converting', 50, 1000, 20) == 92.0       # plafond tant que FFmpeg tourne
    assert sp('downloading', 100, 0, 20) == 30.0        # vrai avancement du téléchargement
    assert sp('downloading', 0, 100, 20) == 45.0        # plafond du téléchargement
    assert sp('organizing', 0, 0, 20) == 90.0
    assert sp('completed', 0, 0, 20) == 100.0
    # Plus long que prévu : approche lente de 99 %, sans jamais l'atteindre
    assert 90 < sp('organizing', 0, 30, 20) < 99
    # Monotone dans le temps et quand la phase avance
    steps = [('downloading', 0, 0), ('downloading', 60, 2), ('downloading', 100, 3), ('converting', 100, 3),
             ('converting', 100, 12), ('converting', 100, 25), ('organizing', 100, 25), ('organizing', 100, 40),
             ('completed', 100, 41)]
    values = [sp(phase, raw, t, 20) for phase, raw, t in steps]
    assert values == sorted(values)


def test_ssf13_song_timing_is_learned_per_audio_second(flask_setup):
    _, _, _, app_mod = flask_setup
    for key in ('song_rate', 'song_secs'):
        core_queue.store.meta_set(key, '0')                 # 0 = valeur par défaut
    assert core_progress._expected_song_seconds(0) == core_progress.SONG_SECS_DEFAULT
    assert core_progress._expected_song_seconds(200) == pytest.approx(200 * core_progress.SONG_RATE_DEFAULT)
    core_progress._learn_song_timing(40, 200)                  # 0,2 s par s d'audio
    rate = 0.08 + 0.3 * (0.2 - 0.08)
    assert core_progress._expected_song_seconds(200) == pytest.approx(200 * rate, rel=1e-3)
    assert core_progress._expected_song_seconds('?') == pytest.approx(20 + 0.3 * (40 - 20), rel=1e-3)
    for key in ('song_rate', 'song_secs'):
        core_queue.store.meta_set(key, '0')


def test_ssf13_status_has_one_progress_line_per_album(flask_setup):
    c, _, _, app_mod = flask_setup
    _drain_queue(app_mod)
    bob = {'uid': uid_for('bob'), 'sub': 'bob', 'role': 'member'}
    album = [_queued_song('bob', f'b{i}') for i in range(3)]
    for song in album:
        song['metadata']['album'] = 'Disque'
    core_queue._enqueue_job(bob, album)
    core_queue._enqueue_job(bob, [_queued_song('bob', 'solo')])
    claimed = core_queue.store.claim_next()                 # b0 en cours
    with core_queue.queue_lock:
        core_queue.download_status['in_progress'] = True
        core_queue.download_status['current_download'] = {
            'url': 'u', 'metadata': claimed[1]['metadata'], 'user_key': uid_for('bob'), 'user_pseudo': 'bob'}
    core_progress._song_clock.update(started=core_worker.time.monotonic() - 10, expected=20.0)
    try:
        with patch.object(core_queue.downloader, 'get_progress', return_value={'phase': 'converting', 'percent': 50}):
            st = c.get('/api/status', headers=auth_headers(sub='bob')).get_json()
            other = c.get('/api/status', headers=auth_headers(sub='carol')).get_json()
        assert 40 < st['current_percent'] < 50              # plus de palier figé à 55 %
        assert [(j['album'], j['total'], j['remaining'], j['active']) for j in st['jobs']] == [
            ('Disque', 3, 3, True), (st['jobs'][1]['album'], 1, 1, False)]
        assert other['jobs'] == []                          # jamais la file d'un autre membre
    finally:
        with core_queue.queue_lock:
            core_queue.download_status['in_progress'] = False
            core_queue.download_status['current_download'] = None
        core_queue.store.finish(claimed[0])
        _drain_queue(app_mod)


def test_ssf13_queued_items_keep_song_duration(flask_setup):
    c, _, _, app_mod = flask_setup
    _drain_queue(app_mod)
    give_cookies(app_mod, uid_for('dur'))
    try:
        r = c.post('/api/download-playlist', headers=auth_headers(sub='dur'), json={'playlist_metadata': {
            'title': 'A', 'artist': 'X', 'songs': [
                {'url': 'https://www.youtube.com/watch?v=aaaaaaaaaaa', 'title': 't1', 'duration': 181},
                {'url': 'https://www.youtube.com/watch?v=bbbbbbbbbbb', 'title': 't2'}]}})
        assert r.status_code == 200
        items = []
        while (claimed := core_queue.store.claim_next()) is not None:
            items.append(claimed[1])
            core_queue.store.finish(claimed[0])
        assert [i['duration'] for i in items] == [181, 0]
        assert core_queue._duration('12.7') == 12 and core_queue._duration('abc') == 0
    finally:
        _drain_queue(app_mod)


# ── SSF-17 : dossiers système du NAS ─────────────────────────────────────────

def test_library_tree_hides_nas_system_folders(flask_setup):
    c, music, *_ = flask_setup
    base = music / uid_for('nas-user')
    album = base / 'ArtistN' / 'AlbumN'
    _make_real_mp3(album / 'a.mp3')
    (base / 'ArtistN' / '@eaDir' / 'folder.png').mkdir(parents=True)  # vignettes du NAS
    (base / '@eaDir').mkdir()

    r = c.get('/api/library', headers=auth_headers(sub='nas-user'))
    assert r.status_code == 200
    artists = r.get_json()['artists']
    assert [a['name'] for a in artists] == ['ArtistN']
    assert [al['name'] for al in artists[0]['albums']] == ['AlbumN']
    assert artists[0]['has_picture'] is False


def test_folder_cover_ignores_directory_named_like_a_picture(flask_setup):
    c, music, *_ = flask_setup
    album = music / uid_for('nas-user') / 'ArtistN' / 'AlbumDir'
    (album / 'folder.png').mkdir(parents=True)  # un dossier, pas une image
    _make_real_mp3(album / 'a.mp3')
    from mutagen.id3 import ID3, APIC
    id3 = ID3()
    id3['APIC'] = APIC(encoding=3, mime='image/png', type=3, desc='', data=_tiny_png_bytes())
    id3.save(album / 'a.mp3')

    # Avant SSF-17 : « folder.png » trouvé, envoi d'un dossier → erreur → 204.
    # Maintenant : le dossier est ignoré et la pochette vient du MP3.
    r = c.get('/api/library/folder-cover?folder_path=ArtistN/AlbumDir',
              headers=auth_headers(sub='nas-user'))
    assert r.status_code == 200
    assert r.data[:3] == b'\xff\xd8\xff'


# ── Export ZIP : seuls les titres exportés sont supprimés ─────────────────────

def test_zip_keeps_songs_added_after_the_build(flask_setup):
    c, music, _, _ = flask_setup
    h, lib = auth_headers(sub='late'), music / uid_for('late')
    old, late, gone = lib / 'A' / 'B' / 'old.mp3', lib / 'A' / 'B' / 'late.mp3', lib / 'C' / 'D' / 'gone.mp3'
    for f in (old, gone):
        f.parent.mkdir(parents=True)
        f.write_bytes(b'ID3')
        (f.parent / 'cover.jpg').write_bytes(b'img')
    c.post('/api/prepare-zip', headers=h)
    assert _wait_zip(c, h)['status'] == 'ready'
    late.write_bytes(b'ID3')
    c.get('/api/download-zip', headers=h).get_data()
    assert late.exists() and (late.parent / 'cover.jpg').exists()
    assert not old.exists()
    assert not (lib / 'C').exists()            # dossier vidé : pochette comprise


# ── Pochettes : tout format devient le .jpg affiché ───────────────────────────

@pytest.mark.parametrize('route, folder, name, view', [
    ('album-cover',  'A/B', 'cover.jpg',  'folder-cover'),
    ('artist-cover', 'A',   'folder.jpg', 'artist-picture'),
])
def test_png_upload_replaces_existing_jpg(flask_setup, route, folder, name, view):
    import io
    from PIL import Image
    c, music, _, _ = flask_setup
    h, d = auth_headers(sub='png'), music / uid_for('png') / folder
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_bytes(b'\xff\xd8ancienne')
    png = io.BytesIO()
    Image.new('RGB', (8, 8), (0, 0, 255)).save(png, 'PNG')
    url = f'/api/library/{route}/upload'

    bad = c.post(url, headers=h, data={'folder_path': folder, 'image': (io.BytesIO(b'nope'), 'x.png')})
    assert bad.status_code == 400 and (d / name).read_bytes() == b'\xff\xd8ancienne'

    ok = c.post(url, headers=h, data={'folder_path': folder, 'image': (io.BytesIO(png.getvalue()), 'x.png')})
    assert ok.status_code == 200
    shown = Image.open(io.BytesIO(c.get(f'/api/library/{view}?folder_path={folder}', headers=h).data))
    assert shown.format == 'JPEG' and shown.convert('RGB').getpixel((4, 4))[2] > 200


# ── Quota : refus avant l'ajout ───────────────────────────────────────────────

def test_quota_refuses_the_whole_album_and_counts_queued_songs(flask_setup):
    c, _, _, app_mod = flask_setup
    _drain_queue(app_mod)
    h, uid = auth_headers(sub='q-album'), uid_for('q-album')
    give_cookies(app_mod, uid)

    def album(n, headers=h):
        songs = [{'url': f'https://www.youtube.com/watch?v={i}', 'title': f't{i}'} for i in range(n)]
        return c.post('/api/download-playlist', headers=headers,
                      json={'playlist_metadata': {'title': 'Alb', 'artist': 'Art', 'songs': songs}})
    try:
        with patch.object(core_config, 'DAILY_DOWNLOAD_LIMIT', 5):
            core_queue.store.daily_increment(uid, core_queue._today())
            r = album(6)
            assert r.status_code == 429 and r.get_json()['code'] == 'daily_limit'
            assert '6 demandés' in r.get_json()['error'] and 'reste 4' in r.get_json()['error']
            assert core_queue.store.queued_songs(uid) == 0       # rien d'ajouté à moitié
            assert album(3).status_code == 200
            assert c.get('/api/status', headers=h).get_json()['daily_left'] == 1
            assert album(2).status_code == 429                   # les 3 en attente comptent
            assert album(1).status_code == 200
            give_cookies(app_mod, ADMIN_DIR)
            assert album(20, admin_headers()).status_code == 200
            assert c.get('/api/status', headers=admin_headers()).get_json()['daily_left'] is None
    finally:
        _drain_queue(app_mod)


# ── Extension : l'échec de l'analyse est visible ──────────────────────────────

def _wait_request(c, headers, rid):
    import time
    for _ in range(200):
        res = c.get(f'/api/queue-direct/status?ids={rid}', headers=headers).get_json()['requests'][rid]
        if res['status'] != 'analyzing':
            return res
        time.sleep(0.02)
    raise AssertionError('analyse jamais terminée')


@pytest.mark.parametrize('extracted, limit, expected', [
    ({'success': False, 'error': 'ERROR: [youtube] abc: Video unavailable'}, 50, 'plus disponible sur YouTube'),
    ({'success': False, 'error': 'ERROR: [youtube] a-b: Autre raison'}, 50, 'Autre raison'),
    ({'success': True, 'songs': []}, 50, 'Aucun titre'),
    ({'success': True, 'songs': [{'url': 'u', 'title': str(i)} for i in range(4)]}, 3, '4 demandés'),
    ({'success': True, 'songs': [{'url': 'u', 'title': 'ok'}]}, 50, None),
])
def test_queue_direct_reports_its_result(flask_setup, extracted, limit, expected):
    c, _, _, app_mod = flask_setup
    _drain_queue(app_mod)
    h, uid = auth_headers(sub='ext-err'), uid_for('ext-err')
    give_cookies(app_mod, uid)
    core_queue._last_error_by_user.pop(uid, None)
    try:
        with patch.object(core_config, 'DAILY_DOWNLOAD_LIMIT', limit), \
             patch.object(core_queue.downloader, 'extract_playlist_metadata', return_value=extracted):
            r = c.post('/api/queue-direct', headers=h, json={
                'url': 'https://music.youtube.com/browse/MPREb_x', 'album': 'Mon album'})
            rid = r.get_json()['request_id']
            res = _wait_request(c, h, rid)
        shown = c.get('/api/status', headers=h).get_json()['last_error']
        if expected is None:
            assert res['status'] == 'queued' and shown is None
            assert core_queue.store.queued_songs(uid) == 1
        else:
            assert res['status'] == 'error' and expected in res['error'] and 'ERROR' not in res['error']
            assert shown['error'] == res['error'] and shown['metadata']['title'] == 'Mon album'
            assert core_queue.store.queued_songs(uid) == 0
        # Un autre membre ne voit pas ce résultat
        other = c.get(f'/api/queue-direct/status?ids={rid}', headers=auth_headers(sub='ext-other')).get_json()
        assert 'redémarrage' in other['requests'][rid]['error']
    finally:
        core_queue._last_error_by_user.pop(uid, None)
        _drain_queue(app_mod)


# ── Historique ────────────────────────────────────────────────────────────────

def test_history_records_retries_and_stays_private(flask_setup):
    c, _, _, app_mod = flask_setup
    _drain_queue(app_mod)
    uid, h = uid_for('hist'), auth_headers(sub='hist')
    give_cookies(app_mod, uid)
    core_queue.store.history_delete(uid, None)
    before = c.get('/api/status', headers=h).get_json()['history_last_id']
    # Deux titres du même album échouent, un troisième est déjà là
    core_queue._enqueue_job({'uid': uid}, [_queued_song('hist', 't1'), _queued_song('hist', 't2')])
    with patch.object(core_queue.downloader, 'download', return_value={'success': False, 'error': 'boom'}):
        while core_worker._worker_step():
            pass
    core_queue.store.history_add(uid, 'skipped', {'title': 't3'})
    try:
        entries = c.get('/api/history', headers=h).get_json()['entries']
        assert [(e['title'], e['status'], e['can_retry']) for e in entries] == [
            ('t3', 'skipped', False), ('t2', 'error', True), ('t1', 'error', True)]
        assert entries[1]['error'] == 'boom' and 'retry_json' not in entries[1]
        assert c.get('/api/status', headers=h).get_json()['history_last_id'] > before
        ids = [e['id'] for e in entries]

        # Un autre membre ne voit, ne relance et n'efface rien
        other = auth_headers(sub='hist-other')
        assert c.get('/api/history', headers=other).get_json()['entries'] == []
        assert c.post('/api/history/retry', headers=other, json={'ids': ids}).status_code == 404
        c.post('/api/history/delete', headers=other, json={'ids': ids})
        assert len(c.get('/api/history', headers=h).get_json()['entries']) == 3

        # Quota insuffisant : refus clair, les échecs restent
        with patch.object(core_config, 'DAILY_DOWNLOAD_LIMIT', 1):
            r = c.post('/api/history/retry', headers=h, json={'ids': ids})
        assert r.status_code == 429 and r.get_json()['code'] == 'daily_limit'
        assert len(c.get('/api/history', headers=h).get_json()['entries']) == 3

        assert c.post('/api/history/retry', headers=h, json={'ids': ids}).get_json()['retried'] == 2
        jobs = c.get('/api/status', headers=h).get_json()['jobs']
        assert len(jobs) == 1 and jobs[0]['total'] == 2      # l'album repart d'un bloc
        assert [p['title'] for p in c.get('/api/status', headers=h).get_json()['pending']] == ['t1', 't2']
        assert [e['title'] for e in c.get('/api/history', headers=h).get_json()['entries']] == ['t3']
        c.post('/api/history/delete', headers=h, json={'all': True})
        assert c.get('/api/history', headers=h).get_json()['entries'] == []
    finally:
        core_queue._last_error_by_user.pop(uid, None)
        core_queue.store.history_delete(uid, None)
        _drain_queue(app_mod)


def test_history_retries_a_link_from_the_extension(flask_setup):
    c, _, _, app_mod = flask_setup
    _drain_queue(app_mod)
    uid, h = uid_for('hist-link'), auth_headers(sub='hist-link')
    give_cookies(app_mod, uid)
    try:
        with patch.object(core_queue.downloader, 'extract_playlist_metadata',
                          return_value={'success': False, 'error': 'coupure'}):
            rid = c.post('/api/queue-direct', headers=h, json={
                'url': 'https://music.youtube.com/browse/MPREb_x', 'album': 'Alb'}).get_json()['request_id']
            _wait_request(c, h, rid)
        entry = c.get('/api/history', headers=h).get_json()['entries'][0]
        assert entry['can_retry'] and entry['title'] == 'Alb'
        with patch.object(core_queue.downloader, 'extract_playlist_metadata',
                          return_value={'success': True, 'songs': [{'url': 'u', 'title': 'ok'}]}):
            assert c.post('/api/history/retry', headers=h, json={'ids': [entry['id']]}).status_code == 200
            import time
            for _ in range(200):
                if core_queue.store.queued_songs(uid):
                    break
                time.sleep(0.02)
        assert core_queue.store.queued_songs(uid) == 1
        assert c.get('/api/history', headers=h).get_json()['entries'] == []
    finally:
        core_queue._last_error_by_user.pop(uid, None)
        _drain_queue(app_mod)


# ── Arrêter un ajout ──────────────────────────────────────────────────────────

@pytest.mark.parametrize('when', ['download', 'conversion'])
def test_cancel_stops_current_song_and_the_rest_of_the_album(flask_setup, when):
    c, music, _, app_mod = flask_setup
    _drain_queue(app_mod)
    sub = f'cancel-{when}'
    uid, h = uid_for(sub), auth_headers(sub=sub)
    give_cookies(app_mod, uid)
    core_queue._enqueue_job({'uid': uid}, [_queued_song(sub, f't{i}') for i in range(3)])
    core_queue._enqueue_job({'uid': uid}, [{**_queued_song(sub, 'autre'), 'metadata': {
        'artist': 'Z', 'album': 'Z', 'title': 'autre'}}])
    job = c.get('/api/status', headers=h).get_json()['jobs'][0]
    temp = core_queue.downloader.temp_dir / 'A - t0.mp3'

    def fake_download(url, metadata, cookiefile=None, cancelled=None, **_):
        temp.write_bytes(b'x')
        assert not cancelled()
        # Un autre membre ne peut pas arrêter cet ajout
        assert c.post('/api/cancel', headers=auth_headers(sub='intrus'), json={'job_id': job['job_id']}).status_code == 404
        assert c.post('/api/cancel', headers=h, json={'job_id': job['job_id']}).status_code == 200
        assert cancelled()
        return ({'success': False, 'error': 'Arrêté'} if when == 'download'
                else {'success': True, 'file_path': str(temp)})
    try:
        with patch.object(core_queue.downloader, 'download', side_effect=fake_download):
            assert core_worker._worker_step()
        assert not temp.exists() and not list((music / uid).rglob('*.mp3'))
        st = c.get('/api/status', headers=h).get_json()
        assert [j['title'] for j in st['jobs']] == ['autre']       # l'autre ajout continue
        assert st['in_progress'] is False and st['last_error'] is None
        assert c.get('/api/history', headers=h).get_json()['entries'] == []
        assert core_queue.store.daily_count(uid, core_queue._today()) == 0
        assert not core_queue.cancelled_ids
        assert c.post('/api/cancel', headers=h, json={'job_id': job['job_id']}).status_code == 404
    finally:
        temp.unlink(missing_ok=True)
        _drain_queue(app_mod)


# ── Playlists ─────────────────────────────────────────────────────────────────

def _m3u(folder):
    return (folder / f'{folder.name}.m3u8').read_text(encoding='utf-8').splitlines()


def test_playlist_gets_its_own_folder_and_m3u8(flask_setup):
    """Un dossier par playlist, chaque titre garde son artiste, le .m3u8 suit les changements."""
    import shutil
    from mutagen.id3 import ID3
    c, music, _, app_mod = flask_setup
    _drain_queue(app_mod)
    give_cookies(app_mod, ADMIN_DIR)
    h, lib = admin_headers(), music / ADMIN_DIR
    folder = lib / 'Playlists' / 'Été 80'
    songs = [{'url': f'https://youtu.be/{i}', 'title': 'Intro' if i < 2 else f't{i}', 'artist': f'Art{i}',
              'artists': [f'Art{i}'], 'track_number': 7} for i in range(3)]

    def fake_download(url, metadata, **_k):
        f = core_queue.downloader.temp_dir / 'pl.mp3'
        _make_real_mp3(f)
        return {'success': True, 'file_path': str(f)}
    try:
        bad = [{**songs[0], 'url': 'http://192.168.1.1/x'}]
        assert c.post('/api/download-playlist', headers=h, json={'playlist_metadata': {
            'type': 'playlist', 'title': 'X', 'songs': bad}}).status_code == 400
        assert c.post('/api/download-playlist', headers=h, json={'playlist_metadata': {
            'type': 'playlist', 'title': 'Été 80', 'songs': songs}}).status_code == 200
        job = c.get('/api/status', headers=h).get_json()['jobs'][0]
        assert (job['album'], job['artist'], job['total']) == ('Été 80', 'Playlists', 3)
        with patch.object(core_queue.downloader, 'download', side_effect=fake_download), \
             patch.object(core_worker, 'lookup_genres', return_value=[]) as genres:
            while core_worker._worker_step():
                pass
        assert [call.args[2] for call in genres.call_args_list] == ['', '', '']
        names = ['001 - Intro.mp3', '002 - Intro.mp3', '003 - t2.mp3']      # homonymes gardés
        assert _m3u(folder) == ['#EXTM3U', *names]
        tags = ID3(folder / names[1])
        assert [str(tags[k]) for k in ('TIT2', 'TPE1', 'TPE2', 'TALB', 'TRCK')] == [
            'Intro', 'Art1', 'Playlists', 'Été 80', '2/3']
        # Jamais « À remplir » : une playlist n'a pas d'année
        assert not [a for a in c.get('/api/library/todo', headers=h).get_json()['albums'] if a['artist'] == 'Playlists']

        rel = 'Playlists/Été 80'
        assert c.post('/api/library/renumber-album', headers=h, json={
            'folder_path': rel, 'paths': [f'{rel}/{n}' for n in reversed(names)]}).status_code == 200
        assert _m3u(folder)[1:] == names[::-1]
        c.post('/api/library/delete-song', headers=h, json={'path': f'{rel}/{names[0]}'})
        assert _m3u(folder)[1:] == [names[2], names[1]]
        c.post('/api/library/album-tags/save', headers=h, json={'folder_path': rel, 'album': 'Eighties'})
        renamed = lib / 'Playlists' / 'Eighties'
        assert [f.name for f in renamed.glob('*.m3u8')] == ['Eighties.m3u8'] and len(_m3u(renamed)) == 3

        # Un titre déplacé dans une playlist garde son artiste ; sorti des playlists, un
        # dossier redevient un album ordinaire
        (lib / 'Zed' / 'Alb').mkdir(parents=True)
        _real_mp3_with(lib / 'Zed' / 'Alb' / 'solo.mp3', TPE1='Zed')
        c.post('/api/library/move', headers=h, json={'source': 'Zed/Alb/solo.mp3', 'target_folder': 'Playlists/Eighties'})
        assert str(ID3(renamed / 'solo.mp3')['TPE1']) == 'Zed' and _m3u(renamed)[-1] == 'solo.mp3'
        c.post('/api/library/move-folder', headers=h, json={'folder_path': 'Playlists/Eighties', 'new_parent': 'Zed'})
        assert (lib / 'Zed' / 'Eighties' / 'solo.mp3').exists() and not list(lib.rglob('*.m3u8'))
    finally:
        _drain_queue(app_mod)
        core_queue.store.history_delete(ADMIN_DIR, None)
        for d in ('Playlists', 'Zed'):
            shutil.rmtree(lib / d, ignore_errors=True)


def test_playlist_m3u8_is_in_the_zip(flask_setup, tmp_path):
    import zipfile
    from core.playlists import refresh_playlist
    from routes.zip import _build_zip
    folder = tmp_path / 'lib' / 'Playlists' / 'Mix'
    folder.mkdir(parents=True)
    _make_real_mp3(folder / '001 - a.mp3')
    refresh_playlist(folder)
    _build_zip('zip-pl', tmp_path / 'lib', [folder / '001 - a.mp3'], tmp_path / 'out.zip')
    assert zipfile.ZipFile(tmp_path / 'out.zip').namelist() == ['Playlists/Mix/001 - a.mp3', 'Playlists/Mix/Mix.m3u8']


_GONE = 'ERROR: [youtube] a: Video unavailable. This video is not available'
_OLD, _NEW = 'https://music.youtube.com/watch?v=old', 'https://music.youtube.com/watch?v=new'


@pytest.mark.parametrize('error, other, shown, retry', [
    (_GONE, _NEW, 'autre version', {'url': _NEW}),
    (_GONE, None, 'plus disponible', None),
    ("Video unavailable. This content isn't available, try again later.", _NEW, 'try again', {'url': _OLD}),
    ('unable to download video data: HTTP Error 403: Forbidden', _NEW, 'autre chemin', {'url': _OLD, 'hls': True}),
    ('HTTP Error 503', _NEW, '503', {'url': _OLD}),
])
def test_failure_waits_for_the_user_before_retrying(flask_setup, error, other, shown, retry):
    """Un échec n'est jamais relancé tout seul : la relance préparée attend « Réessayer »."""
    c, _, _, app_mod = flask_setup
    h, uid = auth_headers(sub='retire'), uid_for('retire')
    give_cookies(app_mod, uid)
    _drain_queue(app_mod)
    with patch.object(core_queue.downloader, 'download', return_value={'success': False, 'error': error}) as download, \
         patch.object(core_queue.downloader, 'find_replacement', return_value=other):
        core_worker._process_song({'url': _OLD, 'user_key': uid, 'duration': 208,
                                   'metadata': {'artist': 'A', 'title': 'T', 'album': 'B'}})
    assert download.call_count == 1 and core_queue.store.pending_count() == 0
    entry = c.get('/api/history', headers=h).get_json()['entries'][0]
    assert entry['status'] == 'error' and shown in entry['error'] and entry['can_retry'] == bool(retry)
    if retry:
        assert c.post('/api/history/retry', json={'ids': [entry['id']]}, headers=h).status_code == 200
        item = core_queue.store.pending_for(uid)[0]
        assert (item['url'], item['hls']) == (retry['url'], retry.get('hls', False))
    _drain_queue(app_mod)
