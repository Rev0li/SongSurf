# Changelog

Version du serveur et du site. L'extension Chrome a son propre numéro (`chrome-extension/manifest.json`).

## 1.2.0 — 2026-12-29

- Vidéos YouTube : sous-titres français et anglais à côté de la vidéo, quand YouTube les donne.

## 1.1.1 — 2026-12-23

- Menu du compte : mot de passe, avatar, déconnexion et suppression du compte, comme dans le portail.

## 1.1.0 — 2026-12-23

- Bouton « Installer l'extension » sur la page Ajouter (ordinateur) : tutoriel et téléchargement.
- SongSurf prévient quand une nouvelle version de l'extension existe (à partir de l'extension 1.6.0).

## 1.0.0 — 2026-12-23

Première version : SongSurf et le portail forment un seul site.

### Un seul site
- Barre commune avec le portail : espace membre, SongSurf, thème, compte.
- Choix clair / sombre partagé, même style partout (MyCss 1.5).
- Une seule connexion, celle du portail.

### Ajouter
- Titres, albums et playlists YouTube Music, en MP3 rangés et étiquetés.
- Une playlist a son dossier et devient une playlist dans Jellyfin.
- Vidéos YouTube entières (admin).
- Historique des ajouts, arrêt d'un ajout en cours.
- Après un échec, rien ne repart tout seul : « Réessayer » ou « Annuler ».
- Titre retiré de YouTube : sa version actuelle est proposée.
- Limite par jour vérifiée avant l'ajout ; chacun son tour quand plusieurs membres ajoutent.

### Ma musique
- Artistes, albums et titres, recherche tolérante, Cover Flow.
- Correction des titres, albums et pochettes, champs manquants à remplir.
- Téléchargement de la bibliothèque en ZIP.

### Sous le capot
- La file survit à un redémarrage, arrêt propre.
- Extension Chrome 1.5.1 : ajout direct depuis YouTube Music, erreurs affichées.
- Application installable sur l'écran d'accueil du téléphone.
- Tests et construction vérifiés à chaque PR.
