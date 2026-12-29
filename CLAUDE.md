# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

SongSurf is a self-hosted YouTube Music downloader with a two-tier proxy architecture:

```
Browser ──portal session──► Caddy (forward_auth) ──identity + X-Proxy-Token──► [SongSurf :SONGSURF_PORT*] ──► yt-dlp ──► FFmpeg ──► /data/music/<uid>/Artist/Album/Title.mp3
```
*\*8081 by default; production NAS runs it on 9000.*

- **SongSurf** (`SongSurf/server/`, always running, single container): Flask app — portal gate (`X-Proxy-Token`), extraction, download queue, MP3 conversion, ID3 tagging, library management, metadata editor API, CORS for the extension. The former **Watcher** (auth proxy + on-demand start/stop of the container) was removed in SSF-16: idle SongSurf uses ~40 MB, the Watcher itself ~30 MB, and it needed the Docker socket.
- **Frontend** (`SongSurf/frontend/`): Svelte 5 (runes) + SvelteKit 3 (adapter-static, config in `vite.config.js`, imports via `#lib/`), built with Node 22 into the Docker image and served by Flask. Mobile first, music-app style (SSF-13): two tabs « Ajouter » (`/`: paste a link → auto analysis → card with « Corriger » folded → « En cours » list) and « Ma musique » (`/library`, stack navigation `?artist=` → `?album=`; `/metadata` redirects there). Bottom tab bar on phones, tabs in the top bar on desktop; download mini bar on every screen. Actions open in bottom sheets (`lib/ui/sheets.js` + `components/sheets/`, the phone Back button closes them): « ⋯ » menus, « Modifier les infos », « Modifier l'album », « Déplacer vers… », « À remplir » wizard, « Récupérer ma musique » (ZIP), expert tools. **Expert mode = admin only** (also 403 server-side). Genre picker = cascade of 22 generic styles + optional precision, English names (`lib/library/genres.js`). Library tree cached in localStorage (`ssf.lib.tree`); cover/artist image URLs are versioned (`?t=<n>` from `ssf.meta.imgv`, bumped only on cover upload — never `Date.now()`, which would defeat the browser cache); the image endpoints send `Cache-Control: private, max-age=86400`. Artist page: albums in an iPod-style Cover Flow (default) or grid, animated switch (`lib/ui/coverMorph.js`) ; page transitions home ⇄ artist ⇄ album via the browser View Transitions API wired to SvelteKit `onNavigate` (`lib/ui/pageTransition.js`, shared cover/photo marked `data-vt="album:<path>"` / `"artist:<path>"`, slow motion `?slowmo=5`). Installable as a home-screen webapp (`static/manifest.json`, loaded with `crossorigin="use-credentials"` for the portal cookie). Map: `docs/FRONTEND_MAP.md`.
- **Browser extension** (`chrome-extension/`): MV3, queues songs/albums/playlists from music.youtube.com into SongSurf, scrapes artist discographies, syncs YouTube cookies for yt-dlp.

Repo layout note: the actual app lives under `SongSurf/SongSurf/` (nested). Paths below are relative to `SongSurf/SongSurf/` unless stated otherwise.

## Commands

All `make` commands run from `SongSurf/SongSurf/`:

```bash
make secrets         # interactive wizard → .env + .secrets (first run)
make up-local        # start in local mode (bridge network, localhost ports)
make up-nas          # start in NAS mode (network_mode: host, portal gate required)
make logs            # stream SongSurf logs
make down / restart  # stop / full restart
make config          # preview resolved compose config
make dev             # Flask backend without Docker (DEV_MODE=true, port 8081)
make frontend-dev    # SvelteKit hot-reload dev server (port 5173)
(cd frontend && npm run check)  # svelte-check (0 errors expected; 12 Svelte deprecation warnings left)
make deploy-nas      # rsync + rebuild + restart on the Synology NAS
make bump-ytdlp      # pin the latest yt-dlp in server/requirements.txt (VERSION=… to force)

# Tests (~310 pytest tests, no linter). CI on every PR: .github/workflows/ci.yml (pytest, svelte-check, build)
pip install -r server/requirements-dev.txt
python3 -m pytest               # from SongSurf/SongSurf/
python3 -m pytest tests/test_organizer.py -q
```

Docker Compose files merge at runtime via `docker/compose-switch.sh` based on `DEPLOY_TARGET` in `.env`: `docker-compose.yml` (base) + `docker-compose.local.yml` (dev) or `docker-compose.nas.yml` (prod, host network).

## Authentication model

Portal gate (AUTH-09, **implemented**: SSF-11 then SSF-12 removed the JWT):

1. Caddy on the VPS asks the portal before each request to `songsurf.` (`forward_auth`). No session → Caddy itself redirects to the portal login (navigation) or answers 401 (API); no SongSurf access → 403. SongSurf never redirects to a login page.
2. Access granted → Caddy sends `X-User-Name` (exact pseudo) / `X-User-Role` / `X-User-Id` (portal UUID) plus the proof `X-Proxy-Token`, after stripping client-sent `X-User-*` and the portal cookie.
3. SongSurf (`user_from_portal_headers()` in `server/auth/portal.py`, the only identity source with `DEV_MODE`) trusts those headers **only** if `X-Proxy-Token` matches `SONGSURF_PROXY_SECRET` (constant-time). Otherwise → 401 JSON (API / extension) or a « passe par le portail » page (`server/templates/use_portal.html`). Empty secret → locked.
4. Identity: `sub` = `X-User-Name` (pseudo: display, logs, events, `.owner`), `uid` = `X-User-Id` (portal UUID, **storage key**, required: 401 without a valid one), `role` = `X-User-Role` lowercased. The old Watcher headers (`X-Watcher-Token`, `X-User-Portal-Id`) open nothing anymore.
5. `/logout` redirects to `REVAUTH_HOME_URL` (the session is the portal's, no cookie here). Downloads keep running.
6. `DEV_MODE=true` bypasses everything with a local admin dev user — never in production.

There are no login forms, password auth, guest sessions or JWT anymore (`?token=`, `access_token`, `AUTH_JWT_SECRET`, `AUTH_SERVICE_LOGIN_URL`, `make token` removed in SSF-12). Contract: `docs/CONNECTOR.md`.

## Storage model

- Production: per-user library `/data/music/<uid>/Artist/Album/Title.mp3`, `uid` = portal UUID (`_user_key()`, SSF-03) — admin included, never derived from the pseudo. Each folder has a `.owner` file holding the exact pseudo. On the NAS the admin library is the Jellyfin music folder bind-mounted on `/data/music/${ADMIN_UID}` (`docker-compose.nas.yml`). Old pseudo-named folders: one-shot `scripts/migrate_to_uid.py` (procedure in `docs/DEPLOY.md` §5.1).
- `DEV_MODE`: same layout, under `/data/music/dev-user-local/`.
- Member ZIP export (`/api/prepare-zip` → 202, built in a background thread; frontend polls `/api/zip-status`; then `/api/download-zip`) **deletes the exported songs after streaming** — by design (temporary libraries); songs added after the ZIP was built are kept — but **only if the whole file was sent** (SSF-14): an interrupted download (network, locked phone, closed tab) keeps the library and the ready ZIP, recoverable with « Récupérer le ZIP ». ZIP export is **disabled for the admin library** (SSF-10): button hidden, both endpoints return 403 `zip_disabled`. `_zip_forbidden()` checks the role *and* the target folder (music root, any mount point — `_is_mount_point()` also reads `/proc/self/mountinfo` because `os.path.ismount` misses same-disk bind mounts), and the post-stream cleanup re-checks it before `rmtree`.
- Persistent state (`server/state_store.py`, SQLite `/data/state/songsurf.db`, volume `./data/state`): download queue, round-robin pointer, per-user daily counters, ZIP export state, download history (500 entries per user). Survives restarts.
- MP3, or for the admin only a whole YouTube video in MP4 (`metadata.video` = its id): one shared folder `config.VIDEO_DIR` (`/data/videos`, on the NAS `/volume1/media/youtube`), outside the music libraries, read by Jellyfin. Never shown in SongSurf's library.

## Backend modules

| File | Responsibility |
|---|---|
| `server/app.py` | Flask app creation, CORS, request size limit, blueprint registration, startup (~125 lines) |
| `server/auth/` | `provider.py`: the only interface (`get_current_user()`, `auth_required`, `is_admin`, 401 response) · `portal.py`: `X-Proxy-Token` proof + `X-User-*` · `dev.py`: local dev user |
| `server/core/` | `config.py`: env settings, data dirs, loggers · `storage.py`: per-user dirs and cookies · `fsfilter.py`: folders the library ignores (NAS `@eaDir`, hidden) · `queue.py`: queue state, `store`, daily quota, enqueue, `downloader` · `worker.py`: download worker, cookie errors, clean stop · `progress.py`: estimated % · `tags.py`: read/write ID3 |
| `server/routes/` | Blueprints, same URLs: `download.py` (status, extract, download) · `extension.py` · `library.py` · `metadata.py` · `admin.py` (numbering, artist genre, iTunes audit, dl-logs) · `zip.py` · `history.py` (history, retry failures) · `pages.py` (SPA, static files, logout, `/api/me`, `/ping`) |
| `server/downloader.py` | yt-dlp wrapper: metadata extraction (single + playlist/album), MP3 download to temp, progress tracking, artist list normalization |
| `server/state_store.py` | `StateStore` (SQLite): persistent queue with round-robin `claim_next`/`finish`, daily counters, ZIP export state; `round_robin_order()` pure helper |
| `server/core/playlists.py` | `Playlists/<name>/<name>.m3u8`: call `refresh_playlist(folder)` after any change to an album folder (no-op outside `Playlists/`) |
| `server/core/videos.py` | `VideoOrganizer`: `<VIDEO_DIR>/<Channel>/<Title>.mp4` + `.jpg` + `.fr.srt`/`.en.srt` (best effort: YouTube often answers 429 for translated captions; catch-up: `scripts/add_subtitles.py`); same interface as `MusicOrganizer` for the worker |
| `server/organizer.py` | File placement `Artist/Album/Title.mp3` (playlist: `Playlists/<name>/001 - Title.mp3`), ID3 tags via Mutagen, featuring detection, album covers (`cover.jpg` + embedded APIC) |
| `shared/events_client.py` | Activity-event push to rev0auth (stdlib-only, copied next to `app.py` in the image): `emit()` fire-and-forget thread, JSONL spool in `logs/events-pending-<source>.jsonl` on failure, replay thread every 5 min |

Full API reference: `docs/API_OR_MODULES.md`.

## Activity events (push to rev0auth)

SongSurf pushes activity events to the auth VPS (`POST $AUTH_EVENTS_URL`, header `X-Events-Secret: $SONGSURF_EVENTS_SECRET`), stored in PostgreSQL and displayed on the admin page `/japprends/songsurf-activity`. Event types: `download_success` / `download_failed` / `zip_export` (server worker + ZIP cleanup); `container_start` / `container_stop` disappeared with the Watcher (SSF-16). Empty `AUTH_EVENTS_URL` disables everything (no-op). Never blocking: 3 s timeout, failures go to the local spool. Deploy order: auth (VPS) first, then NAS.

## Metadata pipeline (ID3)

Written by `organizer._update_tags` on every download:

- `TIT2` title · `TALB` album · `TDRC` year
- `TPE1` artist(s) — **multi-value** (null-separated ID3v2.4): yt-dlp `artists` list, whose entries are **whole names, never split** (`AC/DC`, `Tyler, The Creator`), else the channel name; free text is split only as a last resort; featurings detected in the title are appended. Never a combined `"A & B"` string (it would fragment Jellyfin artists).
- `TPE2` album artist — **always written, single value** (Jellyfin's album-grouping key); album artist for album downloads, falls back to primary artist.
- `TRCK` track number as `n/total` (album position or yt-dlp `track_number`).
- `TCON` genre — **admin downloads only**, auto-fetched from the iTunes Search API (`server/genre_lookup.py`, FR + US storefronts, deduped multi-value, cached per album, silent failure). YouTube itself provides no usable genre.
- `APIC` embedded cover + `cover.jpg` in the album folder.

The metadata editor (« Modifier les infos » sheet → `/api/library/song-meta/save`; album-wide fields → `/api/library/album-tags/save`) accepts `;`-separated values for artist/genre/composer and writes real multi-value frames. `TPE2` deliberately stays single-value.

The folder name always uses only the **primary artist** (first of the list).

Maintenance tools (`server/library_audit.py`, UI on `/metadata`):
- **Per-artist metadata audit** (`/api/library/audit/artist` → report, `/api/library/audit/apply` → write, « ⋯ » menu → « Vérifier avec iTunes »): **admin only** since SSF-13 (403 `admin_only` for members) — runs the iTunes scan on the caller's library (`_user_music_dir`). Compares every album against iTunes (`lookup_album_info`) plus local coherence checks (TPE2 = artist folder, TRCK `n/total`, year consistency, TPE1/TPE2 mismatch, duplicate tracks, missing covers). Missing TRCK values are proposed from the official iTunes tracklist (`lookup_album_tracks`, unambiguous title matches only). Produces checkable recommendations — **nothing is written without explicit user validation**.
- **Manual track renumbering** (admin only, album « ⋯ » → « Numéroter les pistes »): drag-and-drop reorder of the album tracklist (numbered tracks first, unnumbered appended), then `/api/library/renumber-album` rewrites TRCK `1/N…N/N` on the whole album.
- **« À remplir »** (all users, SSF-13): `/api/library/todo` lists albums missing year / TRCK / genre across the library (per-album completeness cached until its MP3s change); the wizard asks only what is missing, album by album (year + genre via `album-tags/save` on the whole album, track numbers via `song-meta/save`).
- **Moving** (`/api/library/move`, `move-folder`): tags follow the target folder — TALB = album, TPE2 = artist, and in TPE1 only the primary artist is replaced (featurings kept). Renaming an album (`album-tags/save` with `album`) renames the folder too.
- **Artist-wide genre** (admin only, artist « ⋯ » → « Genre de l'artiste »): one input applied to every MP3 of the artist (all albums, recursive) via `/api/library/set-artist-genre`; `;`-separated multi-values, confirmation modal before overwrite. Prefilled with the most common genre combination across the artist's albums (`genres` field of `/api/library/album-status`).

## Threading model (SongSurf)

- Main Flask thread: HTTP, validation, enqueue. The queue lives in SQLite (`store`, SSF-03): one album = one job, a single track = a one-song job (`_enqueue_job(user, songs)`), max `MAX_PENDING_JOBS=100` jobs **per user** (`_queue_full`). Daily limit `DAILY_DOWNLOAD_LIMIT` **per member**, admin unlimited (`_daily_limit_for`), also enforced on `/api/queue-direct`: routes add songs only through `_enqueue_checked` (queued songs count, an album is accepted whole or refused whole). `queue_size` in `/api/status` = `store.pending_count()` (all users). The frontend submits everything at once; the server owns ordering and the batch keeps draining even if the page is closed.
- One download worker thread (`_worker_step`): `store.claim_next()` takes the next song **round-robin between users** (each user's songs in arrival order), `_process_song`, then `store.finish()` — a song only leaves the queue once processed, so a restart mid-download re-downloads it (`StateStore._recover`); `_resume_pending_batch()` reopens the progress batch at boot. `_queue_wakeup` (Event) wakes the worker on enqueue. Updates `download_status` under `queue_lock` (lock order: `queue_lock` → store lock).
- `/api/status` `worker`: who uses the worker — members get `songs_before_mine` only, the admin also gets `owner` (pseudo) + `current`.
- Extension queueing is server-side fire-and-forget: `/api/queue-direct` spawns a daemon thread (`_queue_direct_async`) that extracts metadata then `_enqueue_job`, and returns immediately. Extractions are capped at `MAX_CONCURRENT_EXTRACTIONS=2` at once **for everyone** (site and extension, `downloader._extract_info`; the extension also queues its bursts behind its own `_extract_slots` so a link pasted on the site is not stuck behind a whole discography): each yt-dlp extraction spawns a 100–250 MB deno solver, and an uncapped burst from the extension filled the NAS RAM (2026-12-15). Extra threads wait their turn. The outcome is tracked per `request_id` (`/api/queue-direct/status`, in memory): the extension polls it and shows failures; they also appear on the site through `last_error`. No `extension_pending`/visual-queue round-trip anymore — the NAS downloads even with no SongSurf tab open.

## Environment variables

`.env` (non-secret): `DEPLOY_TARGET`, `SONGSURF_PORT` (where Caddy reaches SongSurf), `DAILY_DOWNLOAD_LIMIT`, `MAX_DURATION_SECONDS`, `DEV_MODE`, `REVAUTH_HOME_URL`, `ADMIN_UID` (portal UUID of the admin, NAS only — mount target of the Jellyfin library, compose refuses to start without it), `AUTH_EVENTS_URL` (empty = activity tracking off). `SONGSURF_STATE_DIR` (default `/data/state`) overrides the SQLite location.

`.secrets` (chmod 600, never committed, generated by `make secrets`): `SONGSURF_EVENTS_SECRET` (must match `auth/.secrets` on the VPS), `SONGSURF_PROXY_SECRET` (must match the secret file Caddy reads on the VPS; empty = service locked), `SONGSURF_FLASK_SECRET_KEY`.

`YTDLP_COOKIES_DIR` (default `/data/cookies`, volume `./data/cookies`): **per-user** YouTube cookies `<uid>.txt` (chmod 600, Netscape format) written by the extension via `/api/cookies/update`. yt-dlp always uses the cookies of the job owner — no global file, no fallback on admin cookies: a user without cookies gets `403 {code: 'cookies_missing'}` on `/api/extract`, `/api/preview`, `/api/download`, `/api/download-playlist`, `/api/queue-direct`.

## Gotchas

- `SONGSURF_PROXY_SECRET` must match the secret Caddy reads on the VPS — rotating it requires restarting both sides. Same constraint for `SONGSURF_EVENTS_SECRET` (activity-event push, `auth/.secrets`).
- The SongSurf port must never be exposed to the WAN (NAS firewall: LAN + Tailscale only). Without a valid `X-Proxy-Token`, every request gets 401 anyway.
- CORS (`server/app.py`, ID in `core/config.py`) allows **only** `chrome-extension://<SONGSURF_EXTENSION_ID>`; the ID is pinned by the `key` field of `chrome-extension/manifest.json` (test `test_cors_extension_id_matches_manifest` keeps both in sync). Never re-add `null` or `chrome-extension://*`.
- Extension: never read the artist from `document.title` (it shows the track playing, and just « YouTube Music » on the « Tout afficher » page): `readArtistName()` reads the visible header `h1`; empty → the server picks the artist per album (SSF-18).
- Request bodies are capped at 20 MB (`MAX_REQUEST_MB`, rejected in `before_request` — route-level `try/except` would turn Flask's 413 into a 500).
- `/api/status` only returns the caller's `last_completed` / `last_error` (`_last_*_by_user`); `current_download` is `null` when it belongs to someone else.
- Styling is **MyCss v1.9.0** (CDN, pinned in `frontend/src/app.html`): colours only through `--rv-*` tokens (or the few derived shades in `lib/styles/design-system.css`), never a hard-coded colour; buttons are `.rv-pill` (`gel` = the one main action per screen, `solid`, `danger`, `sm`, `big`, `block`), icon buttons `.rv-icon-btn`. A missing component is added to MyCss, not here. Theme = `data-theme` on `<html>`, shared with the portal through the `rv_theme` cookie on the portal domain. Upgrading MyCss = change the version in the 3 links, here **and** in rev0auth.
- **Version**: `VERSION` in `server/core/config.py` = `frontend/package.json` (tested), shown in the page footer and by `/ping`; the extension has its own number (`manifest.json`). Release = bump both, add a section to `CHANGELOG.md`, deploy, then tag `vX.Y.Z`.
- **Extension offered by the site** (SSF-22): `scripts/build_extension.py` (run by `make deploy-nas`, `up*`, `build`, `frontend-*`) packs `chrome-extension/` into `frontend/static/extension/` (git-ignored; missing = button hidden). `lib/extension.js` asks the extension its version (`externally_connectable`, the only message accepted from the page) and offers install or update. Changing the extension = bump `version` in `manifest.json`, otherwise members are not told.
- **Shared bar** (SSF-21): `shell/TopBar.svelte` is the same bar as rev0auth's `lib/AppNav.svelte` (two separate apps that must look like one site) — change both together, and its look in MyCss only. Its account menu points to the portal's member space (`home_url` in `/api/me` = `REVAUTH_HOME_URL`) with `#mot-de-passe`, `#avatar`, `#supprimer` (the portal opens that dialog), `#console` (admin) and `#deconnexion`; the avatar comes from the portal. SongSurf's own tabs live under it (`shell/Tabs.svelte`, desktop) or at the bottom (`TabBar`, mobile).
- Frontend changes require a rebuild: Docker multi-stage builds it (`make up --build` / `make deploy-nas`); for local no-Docker dev use `make frontend-dev`.
- Cancelling (`/api/cancel`, `queue._cancel_job`): pending songs are deleted, the current one is flagged in `queue.cancelled_ids`, read by yt-dlp's progress hook and re-checked before `organize()` (FFmpeg cannot be interrupted). A cancelled song leaves no history entry and does not count in the quota.
- yt-dlp is **pinned** in `server/requirements.txt` (no update at boot): when YouTube breaks extraction, `make bump-ytdlp` (or `VERSION=…`) then rebuild/`make deploy-nas`.
- Both services run under **waitress** (single process, multi-thread — never gunicorn multi-process: queue/status state is process-global) with `init: true` (tini). SIGTERM → clean exit 0 (SongSurf deletes the current song's temp files; incomplete `*.part`/`*.temp.*` are also purged at boot).
- Values that can be rebound (`config.BASE_MUSIC_DIR`, `config.DEV_MODE`, `queue.store`…) are always read as `config.X` / `queue.store`, never imported by name. `core/` never imports `auth/` or `routes/`.
- Healthcheck uses `$${FLASK_PORT}` (resolved inside the container) — `${…}` would be resolved from the host `.env` and hit the wrong port.
- Walking the library: use `core/fsfilter.py` (`visible_dirs`, `library_mp3s`), never a bare `iterdir()`/`rglob()`: the Synology NAS creates `@eaDir` thumbnail folders next to indexed files (even a folder named `folder.png/` or `title.mp3/`), which showed up as empty albums before SSF-17.
- Path containment checks use `Path.is_relative_to()` everywhere (migrated 2026-06); never reintroduce `str.startswith()` (prefix-match flaw: `/music/user` matches `/music/user2`).
- Extension DOM scraping of music.youtube.com is fragile (virtual scrolling, selector drift) — see memory/project notes.
- The zsh `chpwd` hook on this dev machine (eza tree) hangs non-interactive shells: use `git -C <path>` instead of `cd && git`.

## Roadmap context

- Work follows `docs/PLAN_V1.md` step by step: each ticket is a GitHub issue `[SSF-0X]` that opens with questions the **user** answers before any code. Never decide them yourself.
- Long-term vision: Auth (rev0auth) + SongSurf as two independent services under one unified site. V1 only prepares this (auth isolated behind one interface).
- Frontend: SongSurf is **adapted** to the shared `MyCss` design system, never rebuilt from scratch.
- The public showcase (SongSurf + Jellyfin demo) lives in the `portfolio` repo, not here. Ideas: `docs/VITRINE_IDEAS.md`.

## Documentation map

| File | Contents |
|---|---|
| `README.md` | User/dev-facing overview, quick start, self-hosting |
| `docs/ARCHITECTURE.md` | Components, request lifecycle, threading, frontend |
| `docs/API_OR_MODULES.md` | Full HTTP API + module reference |
| `docs/CONNECTOR.md` | rev0auth ↔ SongSurf portal-gate contract (implemented) |
| `docs/TEST_PLAN.md` | Test matrix (automated + manual) |
| `docs/DEPLOY.md` | NAS deployment guide, `make deploy-nas`, Synology pitfalls |
| `docs/AUDIT_2026-10-15.md` | Audit findings (S/R/E/M/F codes) |
| `docs/PLAN_V1.md` | Step-by-step plan to V1 — decisions are the user's, ask before coding each step |
| `docs/VITRINE_IDEAS.md` | Public showcase ideas for the portfolio (handoff notes) |
| GitHub issues `[SSF-0X]` | One ticket per plan step; handoff = one comment per role (`ticket-handoff` workflow) |
