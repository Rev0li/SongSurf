#!/usr/bin/env python3
"""Empaquette ../chrome-extension pour le site (SSF-22) : frontend/static/extension/
songsurf-clip.zip (fichiers à la racine : l'ouvrir donne directement le bon dossier)
et version.json. Lancé par le Makefile ; sans ces fichiers, le site masque le bouton."""
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT.parent / 'chrome-extension'
OUT = ROOT / 'frontend' / 'static' / 'extension'


def build(out: Path = OUT) -> str:
    version = json.loads((SRC / 'manifest.json').read_text(encoding='utf-8'))['version']
    out.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out / 'songsurf-clip.zip', 'w', zipfile.ZIP_DEFLATED) as z:
        for f in sorted(SRC.rglob('*')):
            rel = f.relative_to(SRC)
            if f.is_file() and not any(p.startswith('.') for p in rel.parts):
                z.write(f, rel)
    (out / 'version.json').write_text(json.dumps({'version': version}), encoding='utf-8')
    return version


if __name__ == '__main__':
    print(f'[ok] extension {build()} -> {OUT}')
