"""SSF-17 : dossiers système du NAS (@eaDir) et dossiers cachés ignorés par la bibliothèque."""
from core.fsfilter import is_system_name, library_mp3s, visible_dirs


def test_is_system_name():
    for name in ('@eaDir', '@Recycle', '.owner', '.cache'):
        assert is_system_name(name)
    for name in ('Artist', 'Album (2024)', 'a@b', 'x.mp3'):
        assert not is_system_name(name)


def test_visible_dirs_skips_system_and_sorts(tmp_path):
    for d in ('b', 'A', '@eaDir', '.hidden'):
        (tmp_path / d).mkdir()
    (tmp_path / 'file.mp3').write_bytes(b'x')
    assert [p.name for p in visible_dirs(tmp_path)] == ['A', 'b']


def test_library_mp3s_ignores_files_and_dirs_under_eadir(tmp_path):
    album = tmp_path / 'Artist' / 'Album'
    album.mkdir(parents=True)
    (album / 'b.mp3').write_bytes(b'x')
    (album / 'a.mp3').write_bytes(b'x')
    # Le NAS range les vignettes d'un titre dans un DOSSIER nommé comme le titre
    (album / '@eaDir' / 'a.mp3').mkdir(parents=True)
    (tmp_path / 'Artist' / '@eaDir').mkdir()
    (tmp_path / 'Artist' / '@eaDir' / 'c.mp3').write_bytes(b'x')
    assert [p.name for p in library_mp3s(tmp_path / 'Artist')] == ['a.mp3', 'b.mp3']
