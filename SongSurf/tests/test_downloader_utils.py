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
