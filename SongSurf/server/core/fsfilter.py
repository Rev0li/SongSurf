"""
Ce que la bibliothèque doit ignorer en parcourant les dossiers (SSF-17).

Le NAS crée ses propres dossiers à côté des fichiers qu'il indexe (`@eaDir`, qui
contient par exemple un dossier `folder.png/` ou `titre.mp3/` de vignettes). Sans
filtre, ils apparaissaient comme des albums vides et pouvaient être pris pour une
pochette ou une chanson. Même règle pour les dossiers cachés (`.xxx`).

Module sans dépendance au reste du serveur : organizer.py et library_audit.py
l'importent aussi.
"""
from pathlib import Path

# Dossier des playlists : Playlists/<nom>/001 - Titre.mp3 (à la place d'un artiste)
PLAYLISTS_DIR = 'Playlists'


def is_system_name(name: str) -> bool:
    """Nom réservé au système ou caché : `@eaDir`, `@Recycle`, `.owner`, `.cache`…"""
    return name.startswith(('@', '.'))


def visible_dirs(parent: Path) -> list[Path]:
    """Sous-dossiers directs de parent, sans les dossiers système, triés par nom."""
    return sorted((d for d in parent.iterdir() if d.is_dir() and not is_system_name(d.name)),
                  key=lambda p: p.name.lower())


def library_mp3s(folder: Path) -> list[Path]:
    """Fichiers .mp3 sous folder (récursif), hors de tout dossier système, triés par nom."""
    out = []
    for f in folder.rglob('*.mp3'):
        rel = f.relative_to(folder)
        if f.is_file() and not any(is_system_name(part) for part in rel.parts[:-1]):
            out.append(f)
    return sorted(out, key=lambda p: p.name.lower())
