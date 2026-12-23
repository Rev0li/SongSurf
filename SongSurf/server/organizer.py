#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
organizer.py - Organisation des fichiers MP3

FONCTIONNALITÉ:
  - Organise les MP3 en structure Artist/Album/Title.mp3
    (playlist : Playlists/<nom>/001 - Title.mp3)
  - Met à jour les tags ID3
  - Gère les doublons
"""

from pathlib import Path
from mutagen.mp3 import MP3
from mutagen.id3 import ID3, TIT2, TPE1, TPE2, TALB, TDRC, TRCK, TCON, APIC
import re
import shutil
import subprocess
import unicodedata
from datetime import datetime
import mimetypes
from PIL import Image
from core.fsfilter import PLAYLISTS_DIR, is_system_name
import io
import logging

logger = logging.getLogger('songsurf')

# « (feat. X) », « [ft. X] » : sans ambiguïté.
_FEAT_BRACKETS = re.compile(r'[(\[]\s*(?:featuring|feat|ft)\b\.?\s*([^)\]]+)[)\]]', re.IGNORECASE)
# « Titre feat. X » : mot entier, après un titre, jusqu'à « - », une parenthèse ou la
# fin. « ft » sans point est refusé après un chiffre (« 6 ft Deep » = des pieds).
_FEAT_BARE = re.compile(
    r'(?:(?<=\S)\s+(?:featuring|feat\.?|ft\.)|(?<=[^\s\d])\s+ft)\s+(\S.*?)(?=\s+[-–—|]\s|\s*[(\[]|\s*$)',
    re.IGNORECASE)


def _split_feat_names(text, known=()):
    """« A, B & C » → [A, B, C], dans l'ordre. Les noms de `known` restent entiers."""
    found = []

    def keep(name):
        def _keep(match):
            found.append((match.start(), name))
            return ',' * len(match.group())  # même longueur : les positions restent justes
        return _keep

    for name in sorted({str(k).strip() for k in known if str(k).strip()}, key=lambda n: (-len(n), n)):
        text = re.sub(rf'(?<!\w){re.escape(name)}(?!\w)', keep(name), text, flags=re.IGNORECASE)
    pos = 0
    for part in re.split(r'([,;&]|\s+(?:and|et)\s+)', text, flags=re.IGNORECASE):
        if part.strip() and not re.fullmatch(r'[,;&]|and|et', part.strip(), re.IGNORECASE):
            found.append((pos, part.strip()))
        pos += len(part)
    return [name for _, name in sorted(found)]


class MusicOrganizer:
    """Organisateur de fichiers musicaux"""

    def __init__(self, music_dir):
        self.music_dir = Path(music_dir)
        self.music_dir.mkdir(exist_ok=True, parents=True)
        self.ffmpeg_bin = shutil.which('ffmpeg')

    def detect_featuring(self, title, artist, known=()):
        """Sépare les featurings du titre. `known` : artistes du titre donnés par
        yt-dlp, jamais découpés (« feat. Earth, Wind & Fire » reste un seul nom).

        Returns: {main_artist, feat_artists (ordre du titre), clean_title, has_feat}
        """
        feat_artists = []

        def collect(match):
            feat_artists.extend(_split_feat_names(match.group(1), known))
            return ' '

        clean_title = _FEAT_BRACKETS.sub(collect, title)
        clean_title = _FEAT_BARE.sub(collect, clean_title)
        if feat_artists:
            clean_title = re.sub(r'\s+', ' ', clean_title).strip()
        else:
            clean_title = title

        return {
            'main_artist': artist,
            'feat_artists': list(dict.fromkeys(feat_artists)),
            'clean_title': clean_title,
            'has_feat': bool(feat_artists),
        }

    def _track_prefix(self, metadata):
        """« 001 - » devant les titres d'une playlist : garde l'ordre, et deux titres
        homonymes d'artistes différents ne se confondent pas."""
        track = str(metadata.get('track_number') or '')
        return f'{int(track):03d} - ' if metadata.get('playlist') and track.isdigit() else ''

    def compute_target(self, metadata):
        """Calcule (album_dir, final_path, feat_info, artist, album) attendus pour
        ce metadata, sans rien écrire. Reproduit exactement le nommage de
        organize() (featuring inclus) afin de détecter les doublons avant ET
        après téléchargement. Artiste et album sont recalés sur un dossier
        existant proche (casse/accents) pour éviter que Jellyfin ne scinde un
        même artiste/album en deux entités (ex: 'Drake' vs 'drake')."""
        raw_artist = metadata.get('artist', 'Unknown Artist')
        album      = metadata.get('album',  'Unknown Album')
        raw_title  = metadata.get('title',  'Unknown Title')

        feat_info = self.detect_featuring(raw_title, raw_artist, metadata.get('artists') or ())
        artist = feat_info['main_artist']
        title  = feat_info['clean_title']
        if feat_info['has_feat']:
            title = f"{title} (feat. {', '.join(feat_info['feat_artists'])})"

        artist = self._clean_filename(artist)
        album  = self._clean_filename(album)
        title  = self._clean_filename(title)

        artist = self._canonical_name(artist, self._existing_dir_names(self.music_dir))
        # Playlist : un dossier à son nom, chaque titre garde son propre artiste
        top_dir = self.music_dir / (PLAYLISTS_DIR if metadata.get('playlist') else artist)
        album   = self._canonical_name(album, self._existing_dir_names(top_dir)) or 'Sans nom'

        album_dir = top_dir / album
        return album_dir, album_dir / f"{self._track_prefix(metadata)}{title}.mp3", feat_info, artist, album

    def target_exists(self, metadata):
        """True si le titre est déjà présent en bibliothèque (mêmes Artist/Album/
        Title). Sert à court-circuiter le téléchargement d'un doublon."""
        try:
            _, final_path, _, _, _ = self.compute_target(metadata)
            return final_path.exists()
        except Exception:
            return False

    def organize(self, file_path, metadata):
        """
        Organise un fichier MP3 téléchargé en structure Artist/Album/Title.mp3.
        Featuring auto-détecté, tags ID3 mis à jour, cover.jpg créé si absent.

        Args:
            file_path (str): Chemin du fichier temporaire
            metadata (dict): {artist, album, title, year, track_number?, track_total?}

        Returns:
            dict: {success, final_path, error}
        """
        try:
            file_path = Path(file_path)

            if not file_path.exists():
                raise FileNotFoundError(f"Fichier non trouvé: {file_path}")

            logger.info(f"📁 Organisation: {file_path.name}")

            year = metadata.get('year', '')

            album_dir, final_path, feat_info, artist, album = self.compute_target(metadata)
            title = final_path.stem.removeprefix(self._track_prefix(metadata))

            if feat_info['has_feat']:
                logger.info(f"   🎭 Featuring détecté: {', '.join(feat_info['feat_artists'])} → artiste principal: {artist}")

            # TPE1 multi-valeurs : artistes extraits + featurings du titre.
            # L'artiste principal reste en première position (dossier + TPE2 fallback).
            # Chaque nom est recalé sur un artiste déjà connu en bibliothèque
            # (casse/accents) pour rester cohérent avec le dossier ci-dessus.
            existing_artists = self._existing_dir_names(self.music_dir)
            tag_artists = [str(a).strip() for a in (metadata.get('artists') or []) if str(a).strip()]
            if not tag_artists:
                tag_artists = [artist]
            for fa in feat_info['feat_artists']:
                if fa not in tag_artists:
                    tag_artists.append(fa)
            tag_artists = [self._canonical_name(a, existing_artists) for a in tag_artists]

            logger.info(f"   🎤 {artist} / 💿 {album} / 🎵 {title} ({year})")

            thumbnail_path = self._find_thumbnail(file_path)

            # Doublon : le titre existe déjà → on ignore (pas de suffixe « (1) »).
            if final_path.exists():
                logger.info(f"   ⏭️ Doublon ignoré (déjà en bibliothèque): {final_path.relative_to(self.music_dir)}")
                try:
                    file_path.unlink()
                except Exception:
                    pass
                if thumbnail_path and thumbnail_path.exists():
                    thumbnail_path.unlink()
                return {
                    'success':    True,
                    'skipped':    True,
                    'final_path': str(final_path.relative_to(self.music_dir)),
                    'timestamp':  datetime.now().isoformat()
                }

            album_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(file_path, final_path)

            self._update_tags(final_path, {
                'artist':       artist,
                'artists':      tag_artists,
                'album_artist': metadata.get('album_artist', ''),
                'album':        album,
                'title':        title,
                'year':         year,
                'track_number': metadata.get('track_number', ''),
                'track_total':  metadata.get('track_total', ''),
            }, thumbnail_path)
            self._ensure_album_cover(album_dir, final_path, thumbnail_path)

            # ── Nettoyage commun ──────────────────────────────────────────
            file_path.unlink()
            if thumbnail_path and thumbnail_path.exists():
                thumbnail_path.unlink()

            logger.info(f"   ✅ Organisé → {final_path.relative_to(self.music_dir)}")

            return {
                'success':    True,
                'final_path': str(final_path.relative_to(self.music_dir)),
                'timestamp':  datetime.now().isoformat()
            }

        except Exception as e:
            logger.error(f"❌ Erreur organisation: {e}")
            return {
                'success':   False,
                'error':     str(e),
                'timestamp': datetime.now().isoformat()
            }

    def _clean_filename(self, name):
        """Nettoie un nom de fichier (supprime les caractères interdits)"""
        forbidden = '<>:"/\\|?*'
        for char in forbidden:
            name = name.replace(char, '')
        name = name.strip()
        return '_' if name in ('.', '..') else name   # sinon : sortie du dossier de l'utilisateur

    def _existing_dir_names(self, parent_dir):
        """Noms des sous-dossiers directs de parent_dir (liste vide si absent)."""
        try:
            if not parent_dir.exists():
                return []
            return [p.name for p in parent_dir.iterdir() if p.is_dir() and not is_system_name(p.name)]
        except Exception:
            return []

    def _fold(self, name):
        """Casse + accents neutralisés, pour comparer deux noms sans faux doublons."""
        nfkd = unicodedata.normalize('NFKD', str(name or ''))
        return ''.join(c for c in nfkd if not unicodedata.combining(c)).casefold().strip()

    def _canonical_name(self, candidate, existing_names):
        """Si `candidate` correspond (casse/accents près) à un nom déjà présent
        en bibliothèque, réutilise ce nom existant — évite que Jellyfin scinde un
        même artiste/album en deux entités à cause d'une variation de casse
        entre deux téléchargements (ex: 'Drake' vs 'drake')."""
        if not candidate:
            return candidate
        folded = self._fold(candidate)
        for existing in existing_names:
            if self._fold(existing) == folded:
                return existing
        return candidate

    def _find_thumbnail(self, mp3_path):
        """Cherche la pochette téléchargée par yt-dlp"""
        mp3_path = Path(mp3_path)
        base_name = mp3_path.stem
        for ext in ('.jpg', '.jpeg', '.png', '.webp'):
            thumbnail = mp3_path.parent / f"{base_name}{ext}"
            if thumbnail.exists():
                logger.debug(f"   🖼️ Pochette trouvée: {thumbnail.name}")
                return thumbnail
        return None

    def _update_tags(self, file_path, metadata, thumbnail_path=None):
        """Met à jour les tags ID3 d'un fichier MP3 avec pochette"""
        try:
            audio = MP3(file_path, ID3=ID3)
            try:
                audio.add_tags()
            except Exception:
                pass

            audio.tags['TIT2'] = TIT2(encoding=3, text=metadata.get('title', ''))

            # TPE1 multi-valeurs (null-séparées en ID3v2.4) : Jellyfin crédite
            # chaque artiste séparément — jamais de chaîne combinée « A & B ».
            artists = [str(a).strip() for a in (metadata.get('artists') or []) if str(a).strip()]
            if not artists:
                artists = [metadata.get('artist', '')]
            audio.tags['TPE1'] = TPE1(encoding=3, text=artists)
            audio.tags['TALB'] = TALB(encoding=3, text=metadata.get('album', ''))

            # TPE2 (album artist) : c'est lui que Jellyfin utilise pour grouper
            # les albums — toujours écrit, fallback sur l'artiste principal.
            album_artist = str(metadata.get('album_artist') or '').strip() or metadata.get('artist', '')
            if album_artist:
                audio.tags['TPE2'] = TPE2(encoding=3, text=album_artist)

            if metadata.get('year'):
                audio.tags['TDRC'] = TDRC(encoding=3, text=metadata.get('year', ''))

            track = str(metadata.get('track_number') or '').strip()
            if track:
                total = str(metadata.get('track_total') or '').strip()
                audio.tags['TRCK'] = TRCK(encoding=3, text=f"{track}/{total}" if total else track)

            # TCON multi-valeurs : genres iTunes (FR puis EN) injectés par le
            # queue worker pour les téléchargements admin. Absent → pas de frame.
            genres = [str(g).strip() for g in (metadata.get('genres') or []) if str(g).strip()]
            if genres:
                audio.tags['TCON'] = TCON(encoding=3, text=genres)

            if thumbnail_path and thumbnail_path.exists():
                img_data, mime_type = self._convert_image_to_jpeg(thumbnail_path)
                if img_data:
                    audio.tags.delall('APIC')
                    audio.tags.add(APIC(
                        encoding=3,
                        mime=mime_type,
                        type=3,
                        desc='Cover',
                        data=img_data
                    ))
                    logger.debug(f"   🖼️ Pochette intégrée ({len(img_data)} bytes, {mime_type})")

            audio.save()
            logger.debug(f"   🏷️ Tags ID3 mis à jour")

        except Exception as e:
            logger.warning(f"⚠️ Erreur tags ID3: {e}")

    def _ensure_album_cover(self, album_dir, track_path, thumbnail_path=None):
        """Crée cover.jpg dans le dossier album si absent."""
        try:
            album_dir = Path(album_dir)
            cover_path = album_dir / 'cover.jpg'
            if cover_path.exists() and cover_path.stat().st_size > 0:
                return False

            img_data = None

            # Priorité: image sidecar yt-dlp (souvent de meilleure qualité)
            if thumbnail_path and Path(thumbnail_path).exists():
                img_data, _ = self._convert_image_to_jpeg(thumbnail_path)

            # Fallback: extraire l'APIC embarqué du MP3
            if not img_data:
                apic_data = self._extract_apic_bytes(track_path)
                if apic_data:
                    img_data = self._convert_image_bytes_to_jpeg(apic_data)

            # Dernier fallback: extraction via ffmpeg (utile pour MP4 et certains flux)
            if not img_data and self._extract_cover_with_ffmpeg(track_path, cover_path):
                logger.debug(f"   🖼️ cover.jpg extrait via ffmpeg: {cover_path.relative_to(self.music_dir)}")
                return True

            if img_data:
                cover_path.write_bytes(img_data)
                logger.debug(f"   🖼️ cover.jpg créé: {cover_path.relative_to(self.music_dir)}")
                return True

        except Exception as e:
            logger.warning(f"⚠️ Erreur création cover.jpg: {e}")

        return False

    def _extract_cover_with_ffmpeg(self, media_path, cover_path):
        """Extrait une image cover.jpg depuis un média avec ffmpeg."""
        try:
            media_path = Path(media_path)
            cover_path = Path(cover_path)
            if not media_path.exists() or not self.ffmpeg_bin:
                return False

            cmd = [
                self.ffmpeg_bin,
                '-y',
                '-i', str(media_path),
                '-map', '0:v:0',
                '-frames:v', '1',
                '-q:v', '2',
                str(cover_path),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=25)
            if proc.returncode == 0 and cover_path.exists() and cover_path.stat().st_size > 0:
                return True

            # Fallback si aucun stream vidéo détecté avec map strict
            cmd_fallback = [
                self.ffmpeg_bin,
                '-y',
                '-i', str(media_path),
                '-frames:v', '1',
                '-q:v', '2',
                str(cover_path),
            ]
            proc2 = subprocess.run(cmd_fallback, capture_output=True, text=True, timeout=25)
            return proc2.returncode == 0 and cover_path.exists() and cover_path.stat().st_size > 0
        except Exception:
            return False

    def _extract_apic_bytes(self, mp3_path):
        """Retourne les bytes APIC embarqués dans un MP3, sinon None."""
        try:
            audio = MP3(mp3_path, ID3=ID3)
            if not audio.tags:
                return None
            for frame in audio.tags.values():
                if isinstance(frame, APIC) and getattr(frame, 'data', None):
                    return frame.data
        except Exception:
            return None
        return None

    def _convert_image_bytes_to_jpeg(self, image_bytes):
        """Convertit des bytes image en JPEG compatible players."""
        try:
            with Image.open(io.BytesIO(image_bytes)) as img:
                if img.mode in ('RGBA', 'LA', 'P'):
                    background = Image.new('RGB', img.size, (255, 255, 255))
                    if img.mode == 'P':
                        img = img.convert('RGBA')
                    background.paste(img, mask=img.split()[-1] if img.mode == 'RGBA' else None)
                    img = background
                elif img.mode != 'RGB':
                    img = img.convert('RGB')

                width, height = img.size
                if width != height:
                    min_dim = min(width, height)
                    left = (width - min_dim) // 2
                    top = (height - min_dim) // 2
                    right = left + min_dim
                    bottom = top + min_dim
                    img = img.crop((left, top, right, bottom))

                max_size = 1000
                if img.width > max_size or img.height > max_size:
                    img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)

                buffer = io.BytesIO()
                img.save(buffer, format='JPEG', quality=90, optimize=True)
                return buffer.getvalue()
        except Exception:
            return None

    def _convert_image_to_jpeg(self, image_path):
        """Convertit une image en JPEG pour compatibilité maximale"""
        try:
            img = Image.open(image_path)
            if img.mode in ('RGBA', 'LA', 'P'):
                background = Image.new('RGB', img.size, (255, 255, 255))
                if img.mode == 'P':
                    img = img.convert('RGBA')
                background.paste(img, mask=img.split()[-1] if img.mode == 'RGBA' else None)
                img = background
            elif img.mode != 'RGB':
                img = img.convert('RGB')

            max_size = 1000

            width, height = img.size
            
            if width != height:
                min_dim = min(width, height)
                left = (width - min_dim) // 2
                top = (height - min_dim) // 2
                right = left + min_dim
                bottom = top + min_dim
                img = img.crop((left, top, right, bottom))
                logger.debug(f"✂️ Image croppée: {min_dim}x{min_dim}")

            if img.width > max_size or img.height > max_size:
                img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)

            buffer = io.BytesIO()
            img.save(buffer, format='JPEG', quality=90, optimize=True)
            return buffer.getvalue(), 'image/jpeg'

        except Exception as e:
            logger.warning(f"⚠️ Erreur conversion image: {e}")
            try:
                with open(image_path, 'rb') as f:
                    img_data = f.read()
                mime_type = mimetypes.guess_type(str(image_path))[0] or 'image/jpeg'
                return img_data, mime_type
            except Exception:
                return None, None

