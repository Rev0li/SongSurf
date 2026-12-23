"""Extension proposée par le site (SSF-22) : paquet et identifiant."""
import json
import sys
import zipfile
from pathlib import Path

from core import config

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
import build_extension  # noqa: E402


def test_package(tmp_path):
    version = build_extension.build(tmp_path)
    assert json.loads((tmp_path / 'version.json').read_text()) == {'version': version}
    with zipfile.ZipFile(tmp_path / 'songsurf-clip.zip') as z:
        names = z.namelist()
        # À la racine : le dossier décompressé se charge tel quel dans Chrome
        assert json.loads(z.read('manifest.json'))['version'] == version
    assert {'background.js', 'content.js', 'popup/popup.html'} <= set(names)
    assert not any(part.startswith('.') for n in names for part in n.split('/'))


def test_site_asks_the_right_extension():
    source = (ROOT / 'frontend/src/lib/extension.js').read_text(encoding='utf-8')
    assert f"'{config.SONGSURF_EXTENSION_ID}'" in source
