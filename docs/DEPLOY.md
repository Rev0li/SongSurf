# Guide de déploiement — SongSurf

Déploiement sur NAS Synology via Docker Compose, accessible depuis l'extérieur via Tailscale + reverse proxy VPS.

> **Déploiement courant** : une fois la première installation faite, utilise `make deploy-nas` depuis `SongSurf/SongSurf/` (rsync + rebuild + restart en une commande, `make deploy-nas-dry` pour prévisualiser). Les pièges Synology sont regroupés en [§11](#11-pièges-synology-make-deploy-nas).

---

## 0. Toggle global Local/NAS

Le projet intègre un switch via variables d'environnement :

- `DEPLOY_TARGET=local` : mode dev (bridge Docker + ports publiés en localhost)
- `DEPLOY_TARGET=nas` : mode production (`network_mode: host`)

Fichiers utilisés :

- `docker-compose.yml` (base commune)
- `docker-compose.local.yml` / `docker-compose.nas.yml` (overrides)
- `docker/compose-switch.sh` (sélectionne le bon combo selon `DEPLOY_TARGET`)

```bash
make up            # démarre selon DEPLOY_TARGET du .env
make up-local      # force le mode local
make up-nas        # force le mode NAS
make config        # vérifier la config résolue
make logs          # suivre les logs
make down          # arrêter
```

---

## Prérequis

- NAS Synology avec Docker (DSM 7+), accès SSH
- (Optionnel) Tailscale pour l'accès VPN
- (Optionnel) VPS avec reverse proxy (Caddy/Nginx) + domaine pour l'accès public
- Un reverse proxy qui authentifie (Caddy `forward_auth` + portail rev0auth) — ou `DEV_MODE=true` pour un usage local sans auth

---

## 1. Préparer le NAS (première fois)

```bash
mkdir -p /volume1/docker/songsurf
cd /volume1/docker/songsurf

# Dossiers de données avec les bons droits (uid container = 1000)
mkdir -p data/music data/temp logs
chmod 777 data/music data/temp logs

# Cookies YouTube par utilisateur (make deploy-nas le crée aussi s'il manque)
mkdir -p data/cookies && chmod 700 data/cookies
```

> ⚠️ Le `chmod 777` est requis si l'uid NAS diffère de 1000 (uid du container `songsurf`). `make init-dirs` le fait automatiquement.

---

## 2. Copier les fichiers

Depuis la machine de dev, la commande tout-en-un :

```bash
make deploy-nas                     # NAS_HOST par défaut = alias SSH nas-songsurf
make deploy-nas NAS_USER=<user> NAS_HOST=<ip> NAS_DIR=/volume1/docker/songsurf
```

`NAS_HOST` vaut par défaut `nas-songsurf`, l'alias de `~/.ssh/config` : son `HostName` pointe sur l'**IP Tailscale** du NAS, stable et joignable hors LAN (l'IP LAN change avec le DHCP). Aucune IP n'est écrite dans le repo, qui est public.

Elle rsync le projet (en excluant `data/`, `logs/`, `.env`, `.secrets`), crée `data/cookies` s'il manque, puis rebuild et relance les containers. `.env` et `.secrets` restent sur le NAS entre les déploiements — les copier une seule fois :

```bash
scp .env .secrets <user>@<nas>:/volume1/docker/songsurf/
```

---

### Vidéos YouTube (admin)

`docker-compose.nas.yml` monte `/volume1/media/youtube` : le créer avant le premier déploiement qui le contient (`mkdir -p /volume1/media/youtube`), avec le même propriétaire que les autres dossiers médias, sinon Docker le crée au nom de root.

Dans Jellyfin, ajouter une fois une bibliothèque de type **Vidéos personnelles** sur ce dossier, et choisir quels comptes la voient (Tableau de bord → Utilisateurs → Accès).

## 3. Générer les secrets

Ne jamais mettre de secrets dans `docker-compose.yml`. Utiliser le générateur interactif :

```bash
make secrets
```

| Fichier | Contenu | Permissions |
|---------|---------|-------------|
| `.env` | Config non-secrète (ports, timeouts, mode, `AUTH_EVENTS_URL`) | 644 |
| `.secrets` | `SONGSURF_EVENTS_SECRET`, `SONGSURF_PROXY_SECRET`, `SONGSURF_FLASK_SECRET_KEY` | 600 |

Les deux sont chargés par Docker Compose via `env_file`. Ne jamais committer `.secrets`.

**Pour la prod avec rev0auth (porte du portail) :** `SONGSURF_PROXY_SECRET` dans `.secrets` = la même valeur que le fichier secret lu par Caddy sur le VPS (`openssl rand -hex 32`, identique octet par octet), `REVAUTH_HOME_URL` dans `.env` = espace membre du portail, `DEV_MODE=false`. Sans secret, le service est verrouillé. Contrat : [`CONNECTOR.md`](CONNECTOR.md).

**Depuis SSF-12 (JWT retiré) :** sur un NAS existant, retirer `AUTH_JWT_SECRET` de `.secrets` et `AUTH_SERVICE_LOGIN_URL` de `.env` (plus lus).

**Depuis SSF-16 (Watcher retiré) :** SongSurf écoute directement sur le port que visait Caddy. Sur un NAS existant, avant le premier `make deploy-nas` :

1. `.env` : `SONGSURF_PORT=<ancien WATCHER_PORT>` (9000 sur le NAS de prod), puis retirer `WATCHER_PORT`, `TARGET_URL`, `TARGET_URL_NAS`, `INACTIVITY_WARN_TIMEOUT`, `INACTIVITY_GRACE_TIMEOUT` (plus lus).
2. `.secrets` : retirer `WATCHER_SECRET` et `WATCHER_FLASK_SECRET_KEY` (plus lus).
3. `make deploy-nas` supprime l'ancien conteneur `watcher` (`--remove-orphans`) ; s'il tient encore le port : `docker rm -f watcher` puis relancer. Image à supprimer ensuite : `docker rmi watcher:latest`.

Rien ne change côté VPS (Caddy vise le même port, même `SONGSURF_PROXY_SECRET`).

**Événements d'activité (optionnel) :** le NAS pousse connexions/téléchargements vers le dashboard admin rev0auth (`/japprends/songsurf-activity`). Sur un NAS existant, ne pas relancer le wizard (il écraserait `.env`/`.secrets`) — ajouter à la main :

```bash
# .env
AUTH_EVENTS_URL=https://rev0li.duckdns.org/japprends/api/songsurf-events
# .secrets — identique à SONGSURF_EVENTS_SECRET dans auth/.secrets (VPS)
SONGSURF_EVENTS_SECRET=<64 hex>
```

⚠️ **Déployer l'auth (VPS) en premier** : l'endpoint d'ingestion doit exister avant d'activer `AUTH_EVENTS_URL` côté NAS. Si l'auth est injoignable, les événements sont spoolés dans `logs/events-pending-*.jsonl` et rejoués toutes les 5 min (URL vide = tracking désactivé, aucun envoi).

---

## 4. Build & démarrage

```bash
cd /volume1/docker/songsurf
./docker/compose-switch.sh up -d --build
./docker/compose-switch.sh logs -f
```

SongSurf est disponible sur `http://<IP-NAS>:<SONGSURF_PORT>` (401 « passe par le portail » sans la preuve de Caddy, sauf `DEV_MODE`).

---

## 5. Mise à jour

Tout changement de code (backend Python **ou** frontend SvelteKit — le frontend est buildé dans l'image Docker multi-stage) :

```bash
make deploy-nas        # depuis la machine de dev
# ou sur le NAS :
./docker/compose-switch.sh up -d --build
```

### 5.1 Migration pseudo → UUID (SSF-03, une seule fois)

Depuis SSF-03, tout ce qui est stocké par utilisateur (bibliothèque, cookies, file, quota, ZIP) est rangé sous l'**UUID du compte portail**, admin compris. Les dossiers créés avant (nommés par pseudo) se migrent une fois :

1. **Relever les UUID** dans l'admin rev0auth (pseudo ↔ UUID de chaque compte qui a une bibliothèque ou des cookies).
2. **`ADMIN_UID`** dans le `.env` du NAS = UUID du compte admin. `docker-compose.nas.yml` monte la musique Jellyfin sur `/data/music/<ADMIN_UID>` et refuse de démarrer sans lui. Aucun fichier ne bouge : seul le point de montage change.
3. **Correspondance** dans `data/state/uid-map.txt` sur le NAS (`sudo`, chmod 600), une ligne par compte :
   ```
   # <dossier actuel>  <uuid du portail>  [pseudo exact, sinon = dossier]
   rev0admin  <uuid-admin>
   <dossier>  <uuid>  <Pseudo>
   ```
4. **Déployer** : `make deploy-nas`.
5. **Simuler puis appliquer** (dans le conteneur, qui voit `/data`) :
   ```bash
   sudo docker exec songsurf python3 tools/migrate_to_uid.py --map /data/state/uid-map.txt
   sudo docker exec songsurf python3 tools/migrate_to_uid.py --map /data/state/uid-map.txt --apply
   ```
   Le script renomme `music/<dossier>` → `music/<uuid>` (+ `.owner`) et `cookies/<dossier>.txt` → `cookies/<uuid>.txt`, retire l'ancien point de montage admin vide, et liste les dossiers sans correspondance. Un **conflit** (dossier UUID déjà rempli) ne déplace rien et sort en code 1 : à régler à la main avant de relancer.
6. **Vérifier** : chaque membre retrouve sa bibliothèque ; `cat data/music/*/.owner` liste les pseudos. Supprimer ensuite `data/state/uid-map.txt`.

---

## 6. Accès Tailscale / VPN

En mode `nas`, les services utilisent `network_mode: host`. Avec Tailscale installé sur le NAS, SongSurf est joignable via l'IP Tailscale : `http://<tailscale-ip>:<SONGSURF_PORT>`.

---

## 7. Reverse proxy public (VPS)

```
Internet → DNS → VPS (Caddy/Nginx + TLS) → Tailscale → NAS (SongSurf)
```

Exemple Caddy :

```caddyfile
songsurf.mondomaine.tld {
    reverse_proxy <ip-tailscale-nas>:<SONGSURF_PORT>
}
```

Exemple Nginx :

```nginx
location / {
    proxy_pass         http://<ip-tailscale-nas>:<SONGSURF_PORT>;
    proxy_set_header   Host $host;
    proxy_set_header   X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_read_timeout 300s;   # téléchargements longs
}
```

> La session est vérifiée par le reverse proxy (porte du portail) : SongSurf n'accepte une identité qu'avec la preuve `X-Proxy-Token` = `SONGSURF_PROXY_SECRET`.

---

## 8. Logs

```bash
./docker/compose-switch.sh logs -f          # logs techniques temps réel
cat logs/activity.log                        # journal d'activité lisible
cat logs/downloads.log                       # journal des téléchargements (pseudo | artiste | album | titre)
```

---

## 9. Dépannage

| Problème | Solution |
|---|---|
| Port non accessible | Vérifier `SONGSURF_PORT` dans `.env` + firewall NAS + `make ps` (un ancien conteneur `watcher` peut encore tenir le port : `docker rm -f watcher`) |
| `Permission denied: /app/logs/…` | `chmod 777 data/music data/temp logs` (uid container ≠ uid host) |
| `yt-dlp` échoue (403, throttling) | Synchroniser les cookies YouTube via l'extension navigateur, ou monter yt-dlp : `make bump-ytdlp` puis `make deploy-nas` (version épinglée, plus de mise à jour au boot) |
| Page « Passe par le portail » alors qu'on est connecté | `SONGSURF_PROXY_SECRET` différent entre `.secrets` et le secret de Caddy (log `X-Proxy-Token invalide`), ou secret absent (log au démarrage) — vérifier caractère par caractère |
| Frontend pas à jour après deploy | Rebuild manquant : `--build` obligatoire (le frontend est compilé dans l'image) |

Pièges spécifiques Synology (rsync, PATH ssh, socket Docker) : voir [§11](#11-pièges-synology-make-deploy-nas).

---

## 10. Sécurité

- Le port de SongSurf (`SONGSURF_PORT`) ne doit **jamais** être exposé au WAN : pare-feu du NAS borné au LAN + Tailscale
- SongSurf n'accepte une identité qu'avec la preuve `X-Proxy-Token` de Caddy (comparaison à temps constant) ; secret vide = verrouillé
- Aucun conteneur n'a accès au socket Docker (le Watcher l'avait, retiré en SSF-16)
- URLs validées (HTTPS + domaines YouTube/YouTube Music uniquement)
- Les containers tournent sous uid 1000 (non-root)
- `restart: unless-stopped` : SongSurf tourne en continu, sauf arrêt manuel

---

## 11. Pièges Synology (`make deploy-nas`)

Problèmes réels rencontrés lors de la mise en place de `make deploy-nas` sur Synology DSM. Le `Makefile` (section `deploy-nas`) intègre déjà tous ces correctifs.

### 11.1 rsync — Permission denied (auth)

**Symptôme**
```
Permission denied, please try again.
rsync: connection unexpectedly closed (code 12)
```

**Cause** : Le dossier `~/.ssh/` n'existait pas sur le NAS — `ssh-copy-id` avait échoué silencieusement.

**Solution**
```bash
# Créer le dossier .ssh sur le NAS
ssh -p 22 rev0li08@<ip-du-nas> "mkdir -p ~/.ssh && chmod 700 ~/.ssh"

# Copier la clé publique
cat ~/.ssh/nas_songsurf.pub | ssh -p 22 rev0li08@<ip-du-nas> \
  "cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
```

---

### 11.2 rsync — Permission denied (service Synology)

**Symptôme** : SSH avec clé fonctionne (`ssh nas-songsurf "echo ok"` = ok) mais rsync échoue quand même avec "Permission denied".

**Cause** : Synology patche son binaire rsync pour vérifier que le service rsync DSM est activé, même en mode SSH.

**Solution** : DSM → Panneau de configuration → Services de fichiers → onglet **rsync** → cocher "Activer le service rsync" (port 22) → Apply.

---

### 11.3 docker-compose introuvable (PATH SSH non-interactif)

**Symptôme**
```
[compose-switch] Aucun moteur Compose trouvé.
```

**Cause** : `/usr/local/bin` n'est pas dans le PATH des sessions SSH non-interactives sur Synology. `docker-compose` est pourtant bien à `/usr/local/bin/docker-compose`.

**Solution** : Préfixer le PATH dans la commande SSH du Makefile :
```bash
PATH=/usr/local/bin:/var/packages/Docker/target/usr/bin:$PATH
```

---

### 11.4 Variables secrets non interpolées (docker-compose V1)

**Symptôme**
```
Missing mandatory value for "environment" option: SONGSURF_FLASK_SECRET_KEY is required
```

**Cause** : Docker-compose V1 (`1.28.5`) ne charge pas `env_file` pour l'interpolation des variables dans `docker-compose.yml` — seulement pour les env vars du container. Le `${VAR:?message}` dans `environment:` nécessite que la variable soit dans le shell.

**Solution** : Sourcer `.env` et `.secrets` avant docker-compose avec `set -a` :
```bash
set -a && . ./.env && . ./.secrets && set +a && docker-compose ...
```
`set -a` exporte automatiquement toutes les variables sourcées vers les sous-processus.

---

### 11.5 docker introuvable (PATH SSH non-interactif)

**Symptôme**
```
sh: docker: command not found
```

**Cause** : Docker (installé via le package DSM "Docker") est dans `/var/packages/Docker/target/usr/bin/`, absent du PATH SSH.

**Solution** : Inclus dans le PATH du Makefile :
```bash
PATH=/usr/local/bin:/var/packages/Docker/target/usr/bin:$PATH
```

Vérification : `ssh nas-songsurf "PATH=/var/packages/Docker/target/usr/bin:\$PATH docker ps"`

---

### 11.6 Permission refusée sur le socket Docker

**Symptôme**
```
PermissionError: [Errno 13] Permission denied
docker.errors.DockerException: Error while fetching server API version
```

**Cause** : `/var/run/docker.sock` appartient à `root:root` (660). `rev0li08` n'est pas dans le groupe root.

**Solution** : Tâche planifiée DSM exécutée au démarrage en tant que `root` :

DSM → Panneau de configuration → Planificateur de tâches → Créer → Tâche déclenchée → Script défini par l'utilisateur

- **Utilisateur** : `root`
- **Événement** : Démarrage
- **Script** :
```bash
chown root:administrators /var/run/docker.sock
chmod 660 /var/run/docker.sock
```

`rev0li08` est dans le groupe `administrators` (gid=101) — ce changement lui donne accès au socket.
Exécuter la tâche manuellement après création pour l'appliquer sans reboot.

> Cette tâche est nécessaire à chaque redémarrage du NAS car `/var/run/` est recréé au boot.

### Récapitulatif de la configuration NAS actuelle

| Élément | Valeur |
|---|---|
| Host (`NAS_HOST`) | alias SSH `nas-songsurf` (dans `~/.ssh/config`, `HostName` = IP Tailscale du NAS) |
| User | `rev0li08` |
| Port SSH | `22` |
| Clé SSH | `~/.ssh/nas_songsurf` |
| Dossier deploy | `/volume1/docker/songsurf/` |
| docker-compose | `/usr/local/bin/docker-compose` (v1.28.5) |
| docker | `/var/packages/Docker/target/usr/bin/docker` |
| `.env` / `.secrets` | Sur le NAS uniquement — jamais dans git, exclus du rsync, copiés une fois via `scp` |

---

## 12. Plus tard — CI/CD automatique

Piste : un runner GitHub Actions auto-hébergé sur le NAS (connexion **sortante** vers GitHub, aucun port entrant). Sur `git push main`, le runner exécute `make deploy-nas` localement.
