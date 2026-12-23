"""
Tests for YouTubeDownloader utility methods (pure logic, no network/yt-dlp calls).
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'server'))

import pytest
from unittest.mock import patch


# Import utility methods without triggering yt-dlp network calls
@pytest.fixture(scope='module')
def downloader(tmp_path_factory):
    tmp = tmp_path_factory.mktemp('dl')
    # Patch ffmpeg detection so it doesn't fail in CI
    with patch('shutil.which', return_value=None):
        from downloader import YouTubeDownloader
        return YouTubeDownloader(tmp / 'temp', tmp / 'music')


# ── _normalize_url ────────────────────────────────────────────────────────────

class TestNormalizeUrl:
    # music.youtube.com est préservé (contenus exclusifs YT Music)
    def test_music_youtube_preserved(self, downloader):
        url = 'https://music.youtube.com/watch?v=dQw4w9WgXcQ'
        assert downloader._normalize_url(url) == url

    def test_music_youtube_with_extra_params_preserved(self, downloader):
        url = 'https://music.youtube.com/watch?v=abc123&list=PLabc'
        assert downloader._normalize_url(url) == url

    def test_regular_youtube_unchanged(self, downloader):
        url = 'https://www.youtube.com/watch?v=abc123'
        assert downloader._normalize_url(url) == url

    def test_youtu_be_unchanged(self, downloader):
        url = 'https://youtu.be/abc123'
        assert downloader._normalize_url(url) == url


# ── _split_artists / _artist_list ─────────────────────────────────────────────

class TestSplitArtists:
    def test_single_artist(self, downloader):
        assert downloader._split_artists('Queen') == ['Queen']

    def test_ampersand_split(self, downloader):
        assert downloader._split_artists('ArtisteA & ArtisteB') == ['ArtisteA', 'ArtisteB']

    def test_comma_and_et_split(self, downloader):
        assert downloader._split_artists('A, B et C') == ['A', 'B', 'C']

    def test_topic_suffix_stripped(self, downloader):
        assert downloader._split_artists('Daft Punk - Topic') == ['Daft Punk']

    def test_empty_returns_empty_list(self, downloader):
        assert downloader._split_artists('') == []
        assert downloader._split_artists(None) == []


class TestArtistList:
    def test_ytdlp_list_has_priority(self, downloader):
        assert downloader._artist_list(['A', 'B'], 'Fallback') == ['A', 'B']

    def test_fallback_string_split(self, downloader):
        assert downloader._artist_list(None, text='A & B') == ['A', 'B']

    # Valeurs réelles de YT Music : un groupe = une entrée, une collaboration = plusieurs.
    @pytest.mark.parametrize('name', [
        'AC/DC', 'Earth, Wind & Fire', 'Tyler, The Creator', 'Simon & Garfunkel', 'Florence + The Machine'])
    def test_band_names_stay_whole(self, downloader, name):
        assert downloader._artist_list([name], 'autre chaîne') == [name]
        assert downloader._artist_list(None, f'{name} - Topic') == [name]

    def test_collaboration_list_kept(self, downloader):
        names = ['JAŸ-Z', 'Kanye West', 'Otis Redding']
        assert downloader._artist_list(names, 'JAŸ-Z') == names

    def test_feat_inside_an_entry_is_split(self, downloader):
        assert downloader._artist_list(['Black Mozarts feat. Outburst']) == ['Black Mozarts', 'Outburst']

    def test_deduplication(self, downloader):
        assert downloader._artist_list(['A', 'B', 'A']) == ['A', 'B']


class TestAlbumArtists:
    def test_album_uses_real_name_and_owner_cookies(self, downloader):
        # Un album ne donne que les chaînes ; le vrai nom vient de la fiche du 1er titre.
        info = {'title': 'Album - Greatest Hits', 'entries': [
            {'id': 'a', 'title': 'September', 'channel': 'Earth Wind & Fire'},
            {'id': 'b', 'title': 'Duo', 'channel': 'Someone - Topic'}]}
        first = {'success': True, 'metadata': {
            'artist': 'Earth, Wind & Fire', 'uploader': 'Earth Wind & Fire', 'year': '1978'}}
        with patch('downloader.yt_dlp.YoutubeDL') as ydl, \
             patch.object(downloader, 'extract_metadata', return_value=first) as extract:
            ydl.return_value.__enter__.return_value.extract_info.return_value = info
            r = downloader.extract_playlist_metadata('https://music.youtube.com/playlist?list=OLAK5uy_x',
                                                     cookiefile='/c.txt')
        assert extract.call_args.kwargs['cookiefile'] == '/c.txt'
        assert r['artist'] == 'Earth, Wind & Fire'
        assert [s['artist'] for s in r['songs']] == ['Earth, Wind & Fire', 'Someone']


# ── _strip_artist_prefix (bug : « artiste - » collé au titre) ──────────────────

class TestStripArtistPrefix:
    def test_strips_matching_artist_prefix(self, downloader):
        assert downloader._strip_artist_prefix('Queen - Bohemian Rhapsody', ['Queen']) == 'Bohemian Rhapsody'

    def test_case_insensitive(self, downloader):
        assert downloader._strip_artist_prefix('queen - Somebody', ['Queen']) == 'Somebody'

    def test_keeps_title_when_prefix_not_an_artist(self, downloader):
        # « 24 » n'est pas l'artiste connu → on ne coupe pas un titre légitime.
        assert downloader._strip_artist_prefix('24 - 7', ['Kehlani']) == '24 - 7'

    def test_no_dash_unchanged(self, downloader):
        assert downloader._strip_artist_prefix('Just A Title', ['Queen']) == 'Just A Title'

    def test_empty_remainder_unchanged(self, downloader):
        assert downloader._strip_artist_prefix('Queen - ', ['Queen']) == 'Queen - '


# ── _detect_type ──────────────────────────────────────────────────────────────

class TestDetectType:
    def test_watch_url_is_song(self, downloader):
        assert downloader._detect_type('https://www.youtube.com/watch?v=abc') == 'song'

    def test_playlist_url_detected(self, downloader):
        assert downloader._detect_type('https://music.youtube.com/playlist?list=PLabc') == 'playlist'

    def test_browse_url_is_playlist(self, downloader):
        assert downloader._detect_type('https://music.youtube.com/browse/MPREb_abc123') == 'playlist'

    def test_video_with_list_is_song(self, downloader):
        # Has both v= and list=, v= takes precedence
        assert downloader._detect_type('https://www.youtube.com/watch?v=abc&list=PLxyz') == 'song'

    def test_empty_url_defaults_to_song(self, downloader):
        assert downloader._detect_type('') == 'song'


# ── _primary_artist ───────────────────────────────────────────────────────────

class TestPrimaryArtist:
    def test_single_artist(self, downloader):
        assert downloader._primary_artist('Daft Punk') == 'Daft Punk'

    def test_topic_suffix_stripped(self, downloader):
        assert downloader._primary_artist('Daft Punk - Topic') == 'Daft Punk'

    def test_comma_separated_keeps_first(self, downloader):
        assert downloader._primary_artist('Artist A, Artist B') == 'Artist A'

    def test_ampersand_keeps_first(self, downloader):
        assert downloader._primary_artist('Jay-Z & Kanye West') == 'Jay-Z'

    def test_pipe_separator_keeps_first(self, downloader):
        assert downloader._primary_artist('Artist A | Artist B') == 'Artist A'

    def test_and_keyword_and_tight_slash_do_not_split(self, downloader):
        assert downloader._primary_artist('Simon and Garfunkel') == 'Simon and Garfunkel'
        assert downloader._primary_artist('AC/DC') == 'AC/DC'

    def test_none_input(self, downloader):
        assert downloader._primary_artist(None) == 'Unknown Artist'

    def test_empty_string(self, downloader):
        assert downloader._primary_artist('') == 'Unknown Artist'

    def test_whitespace_only(self, downloader):
        assert downloader._primary_artist('  ') == 'Unknown Artist'


# ── _clean_filename ───────────────────────────────────────────────────────────

class TestCleanFilename:
    def test_clean_name_unchanged(self, downloader):
        assert downloader._clean_filename('Normal Song Name') == 'Normal Song Name'

    def test_colon_removed(self, downloader):
        assert downloader._clean_filename('Title: Subtitle') == 'Title Subtitle'

    def test_slash_removed(self, downloader):
        assert downloader._clean_filename('AC/DC') == 'ACDC'

    def test_question_mark_removed(self, downloader):
        assert downloader._clean_filename('Who Are You?') == 'Who Are You'

    def test_asterisk_removed(self, downloader):
        assert downloader._clean_filename('Guns N* Roses') == 'Guns N Roses'

    def test_all_forbidden_chars(self, downloader):
        result = downloader._clean_filename('<>:"/\\|?*')
        assert result == ''

    def test_trailing_whitespace_stripped(self, downloader):
        assert downloader._clean_filename('  Spaces  ') == 'Spaces'


# ── Album ou playlist ─────────────────────────────────────────────────────────

@pytest.mark.parametrize('url,list_id,kind', [
    ('https://music.youtube.com/browse/MPREb_x', 'OLAK5uy_x', 'album'),
    ('https://music.youtube.com/playlist?list=OLAK5uy_x', 'OLAK5uy_x', 'album'),
    ('https://music.youtube.com/playlist?list=PLx', 'PLx', 'playlist'),
    ('https://music.youtube.com/browse/VLRDCLAK5uy_x', 'RDCLAK5uy_x', 'playlist'),
])
def test_album_or_playlist_from_youtube_id(downloader, url, list_id, kind):
    info = {'id': list_id, 'title': 'T', 'uploader': 'Someone', 'entries': [
        {'id': 'a', 'title': 'ok', 'channel': 'X - Topic'}, {'id': 'b', 'title': '[Private video]'}]}
    with patch.object(downloader, '_extract_info', return_value=info):
        r = downloader.extract_playlist_metadata(url)
    assert r['type'] == kind
    assert [(s['title'], s['artist']) for s in r['songs']] == [('ok', 'X')]      # vidéo privée écartée


@pytest.mark.parametrize('channel,title,expected', [
    ('Queen Official', 'Queen – Bohemian Rhapsody (Official Video Remastered)', ('Bohemian Rhapsody', 'Queen')),
    ('Metallica', 'Metallica: Enter Sandman (Official Music Video)', ('Enter Sandman', 'Metallica')),
    ('AC/DC', 'Highway to Hell (Live At River Plate, December 2009)',
     ('Highway to Hell (Live At River Plate, December 2009)', 'AC/DC')),
    ('X', 'Mission: Impossible (Official)', ('Mission: Impossible (Official)', 'X')),
])
def test_playlist_titles_are_cleaned(downloader, channel, title, expected):
    info = {'id': 'PLx', 'title': 'T', 'uploader': 'Someone', 'entries': [{'id': 'a', 'title': title, 'channel': channel}]}
    with patch.object(downloader, '_extract_info', return_value=info):
        s = downloader.extract_playlist_metadata('https://music.youtube.com/playlist?list=PLx')['songs'][0]
    assert (s['title'], s['artist']) == expected


@pytest.mark.parametrize('entry,ok', [
    ({'title': 'Restart.', 'channel': 'barnacle boi - Topic', 'duration': 208}, True),
    ({'title': 'Barnacle Boi - Restart (Official Audio)', 'channel': 'Barnacle Boi', 'duration': 210}, True),
    ({'title': 'barnacle boi - restart', 'channel': 'WAVY', 'duration': 208}, False),        # remis en ligne par un tiers
    ({'title': 'Restart. (sped up)', 'channel': 'barnacle boi', 'duration': 208}, False),
    ({'title': 'Restart.', 'channel': 'barnacle boi', 'duration': 170}, False),               # autre version
    ({'title': 'Restart.', 'channel': 'barnacle boi', 'duration': 208, 'id': 'old'}, False),  # celle qui a échoué
    ({'title': 'Restart.', 'channel': 'barnacle boi', 'duration': None}, False),
])
def test_find_replacement_is_strict(downloader, entry, ok):
    with patch.object(downloader, '_extract_info', return_value={'entries': [{'id': 'new', **entry}]}):
        found = downloader.find_replacement('https://music.youtube.com/watch?v=old',
                                            {'artist': 'barnacle boi', 'title': 'Restart.'}, 208)
    assert found == ('https://music.youtube.com/watch?v=new' if ok else None)


@pytest.mark.parametrize('error,video,formats,ok', [
    ('unable to download video data: HTTP Error 403: Forbidden', False, ['webm', 'm3u8'], True),
    ('unable to download video data: HTTP Error 403: Forbidden', True, ['webm'], False),   # déjà en HLS
    ('Video unavailable', False, ['webm'], False),
])
def test_refused_song_is_retried_through_hls(tmp_path, error, video, formats, ok):
    from downloader import AUDIO_FORMAT, YouTubeDownloader
    from yt_dlp.utils import DownloadError
    d, tried = YouTubeDownloader(tmp_path / 'temp', tmp_path / 'music'), []

    def fake(url, name, audio_format=AUDIO_FORMAT, **_):
        tried.append('m3u8' if 'm3u8' in audio_format else 'webm')
        if tried[-1] == 'webm':
            (d.temp_dir / f'{name}.webm.part').write_bytes(b'x')
            raise DownloadError(error)
        (d.temp_dir / f'{name}.mp3').write_bytes(b'x')
    with patch.object(d, '_download_to_temp', side_effect=fake):
        res = d.download('https://music.youtube.com/watch?v=a', {'artist': 'A', 'title': 'T [x]',
                                                                 **({'video': 'a'} if video else {})})
    assert (tried, res['success']) == (formats, ok)
    assert not ok or not list(d.temp_dir.glob('*.part'))
