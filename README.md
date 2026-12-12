# RSIM-TOOLS

Appli PC (Windows) pour le sim racing. Elle reprend les réglages FFB et graphismes de RSIM Dash d125, ainsi que la capture vidéo de RSIM Dash.

| Onglet | Contenu |
|---|---|
| **FFB** | Réglage MOZA R12 V2 par sensation, valeurs Pit House, réglages dans le jeu, presets, export `.mzpreset`, overlay FFB en jeu |
| **Profils volant** | 1 clic par jeu et par catégorie : crée un préréglage Pit House (`.mzpreset` dans `Bureau\ffb-RSIM`, à importer) et règle le FFB du jeu (AC, ACC), sinon donne la liste des valeurs à mettre à la main |
| **Graphismes** | Scan du PC, modes perf / équilibré / qualité / éco, aperçu, appliquer, restaurer (LMU + table `GAMES`) |
| **Assetto Corsa** | Graphismes, CSP, NeckFX, FFB par style de conduite, touches, mods, sessions, sauvegarde |
| **Studio (timeline)** | Vrai montage : plusieurs vidéos à la suite, coupe à la tête de lecture, raccourcir par les bords, changer l'ordre, dupliquer, volume et son coupé par clip, cadrage/zoom par clip, 20 transitions (fondus, volets, glisses, cercle, zoom…), musiques et sons importés (volume, fondus), dashs/overlays/éléments sur une durée choisie, annuler/rétablir, projets enregistrés, export MP4 original ou TikTok 9:16 |
| **Montage** | Capture en qualité native (60 i/s minimum) avec la télémétrie de RSIM Dash, son du jeu + micro au choix, galerie. Sur une vidéo : tous les dashs, overlays, packs et éléments de l'éditeur de dash (avec aperçu), déplacés, agrandis, tournés. Export MP4 en format original ou TikTok 9:16 (recadré ou image entière sur fond flou), photos |

## Installer

1. Copie le dossier où tu veux, par exemple `C:\rsim-tools`.
2. Double-clique `build.bat`. Il fabrique `RSIM-TOOLS.exe` et met un raccourci sur le Bureau. Pour tester sans fabriquer l'exe, utilise `start.bat`.
3. **Pit House** : RSIM-TOOLS ne règle jamais la base MOZA directement (pas de SDK). Il crée des préréglages `.mzpreset` dans `Bureau\ffb-RSIM`, que tu importes dans Pit House.
4. **ffmpeg** : celui de `C:\rsim-dash\ffmpeg.exe` est repris tout seul. Sinon, va dans Montage > Réglages > Installer ffmpeg.
5. Optionnel : pose `rsim.ico` à côté pour l'icône.

## Lien avec RSIM Dash (télémétrie des vidéos)

- RSIM Dash (port 8890) garde 10 min de télémétrie compacte à 60 Hz. Elle contient le chrono de la spéciale ou du tour en cours, le rapport, l'angle du volant, la vitesse, le TC, l'ABS, l'accélérateur, le frein et l'embrayage.
- RSIM-TOOLS (port 8891) la recopie toutes les 2 s et la cale sur chaque vidéo, dans le `.json` à côté du `.mp4`.
- Les dashs et leur dessin viennent de RSIM Dash : il doit être lancé pour placer des dashs et exporter.
- Les vidéos de `C:\rsim-dash\videos` apparaissent aussi dans la galerie (en lecture seule).

## Raccourcis capture (différents de RSIM Dash)

| Action | Raccourci |
|---|---|
| Enregistrer / arrêter | `CTRL+ALT+F9` |
| Clip du replay | `CTRL+ALT+F10` |
| Photo | `CTRL+ALT+F11` |
| Replay on / off | `CTRL+ALT+F12` |

## Règles

- On écrit dans les fichiers d'un jeu **seulement jeu fermé**, avec une sauvegarde avant et une restauration possible.
- Le dépôt ne contient **ni ffmpeg, ni rien d'extrait des jeux, ni tes vidéos ou réglages** (voir `.gitignore`).

## Fichiers

| Fichier | Rôle |
|---|---|
| `rsim_tools.py` | Lanceur : fenêtre, overlay FFB |
| `server.py` | Serveur local et toutes les routes |
| `pithouse.py`, `rigs.py` | Préréglages Pit House (`.mzpreset`), profils volant |
| `optimize.py`, `devices.py` | Réglages graphiques, scan du PC et des jeux |
| `acsuite.py`, `inputs.py`, `telemetry.py` | Espace AC, touches clavier, jeu en cours ou non |
| `capture.py`, `telelink.py`, `exporter.py`, `studio.py` | Capture vidéo, télémétrie de RSIM Dash, export avec dashs, projets du Studio et musiques |
| `web/` | Pages : `index`, `ffb`, `volant`, `graphisme`, `ac`, `montage`, `studio`, `render` |
