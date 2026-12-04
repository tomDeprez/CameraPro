<p align="center"><img src="assets/banner.svg" alt="CameraPro : téléphones et écrans en caméras, lives simultanés sur Twitch, Kick et TikTok" width="100%"></p>

<h1 align="center">CameraPro</h1>

<p align="center">
  <b>Transformez un téléphone ou un autre PC en caméra de haute qualité, et diffusez en direct sur Twitch, Kick et TikTok en même temps.</b><br>
  Régie de streaming locale pour Windows : caméra virtuelle, multistream, chat unifié. Rien ne passe par un serveur tiers.
</p>

<p align="center">
  <img alt="Windows 10 et 11" src="https://img.shields.io/badge/Windows-10%20%7C%2011-7c5cff?style=for-the-badge">
  <img alt="Python 3.12" src="https://img.shields.io/badge/Python-3.12-ff3d8b?style=for-the-badge">
  <img alt="Encodage matériel" src="https://img.shields.io/badge/Encodage-mat%C3%A9riel-ff8a3d?style=for-the-badge">
  <img alt="100 % local" src="https://img.shields.io/badge/100%25-local-3de1ff?style=for-the-badge">
</p>

<p align="center">
  <a href="https://github.com/tomDeprez/CameraPro/releases/latest/download/CameraPro-Setup.exe">
    <img alt="Télécharger CameraPro pour Windows" src="https://img.shields.io/badge/T%C3%A9l%C3%A9charger%20pour%20Windows-CameraPro--Setup.exe-ff3d8b?style=for-the-badge&logo=windows&logoColor=white">
  </a>
</p>

> **In English:** CameraPro turns a phone (or another computer's screen) into a high-quality webcam on Windows and
> multistreams it to Twitch, Kick and TikTok at once, each in its own format (landscape or vertical). Local-first
> phone-as-webcam and lightweight OBS companion: virtual camera, hardware encoding, unified chat and viewer counts.

## Ce que ça fait

| | |
|---|---|
| **Téléphone en webcam** | Ouvrez un lien sur le téléphone : sa caméra arrière devient une webcam `OBS Virtual Camera` dans Teams, Zoom, Discord, etc. Encodage matériel H.264 sur le téléphone, définition et débit au choix. La caméra (grand angle, ultra grand angle, frontale) et les 30 ou 60 images par seconde se choisissent sur le téléphone même. |
| **Écran d'un autre PC** | Même lien, type « Ordinateur » : l'autre PC partage son écran ou son jeu, avec le son. Le PC de jeu ne fait que capturer, la régie encode les lives. |
| **Plusieurs sources** | Autant de téléphones et d'écrans que voulu, chacun avec sa définition, ses images par seconde et sa qualité. Un clic pour changer de source en plein direct. |
| **Multistream** | Twitch, Kick, TikTok ou tout autre serveur RTMP en même temps, jusqu'à 8 lives, plusieurs comptes par plateforme. Chacun dans son format : 1920 × 1080 horizontal, 1080 × 1920 vertical, débit et cadrage au choix. |
| **Scènes par plateforme** | Un éditeur glisser-déposer par live : posez les sources sur le canevas, déplacez-les et redimensionnez-les avec des guides aimantés, choisissez forme (rectangle, coins arrondis, cercle) et contour (ligne, néon, dégradé, ombre). Modèles prêts à l'emploi, plusieurs templates, annulation avec Ctrl+Z, enregistrement explicite : le direct ne change qu'au moment où vous enregistrez. Sous le moniteur, choisissez le template envoyé aux lives (transition au choix : fondu, glissement, volet, fondu au noir) et la plateforme dont vous voulez voir le rendu réel. |
| **Suivi des visages** | Par live ou par calque : le cadre zoome sur votre visage, et recule pour montrer tout le monde quand quelqu'un vous rejoint. Détection légère, cinq fois par seconde. |
| **Image améliorée** | Par source : plus nette, un peu plus de contraste et de couleur. Appliqué une fois à la réception, donc visible sur toutes les sorties ; environ 0,15 cœur par source en 1080p. |
| **Alertes** | Abonnement, cadeau, raid, bits, follow : le pseudo s'affiche sur le live avec un jingle. Jingles originaux fournis, ou vos propres sons. |
| **TikTok sans clé de stream** | Deux voies. Par Streamlabs, partenaire de TikTok : connectez-vous une fois, CameraPro ouvre le live et reçoit sa clé à chaque lancement (il faut l'accès TikTok LIVE de Streamlabs). Ou par TikTok LIVE Studio : la caméra virtuelle peut montrer le rendu d'un live, scènes comprises. |
| **Chat unifié** | Les messages Twitch, Kick et TikTok au même endroit, avec le nombre de spectateurs par plateforme et le total. |
| **Contrôle du flux** | Indicateur Bon / Moyen / Mauvais sur chaque source et chaque live, images perdues, débit réel. |

## Installer

Ouvrez **PowerShell** (menu Démarrer, tapez « PowerShell ») et collez cette ligne :

```powershell
irm https://raw.githubusercontent.com/tomDeprez/CameraPro/main/install.ps1 | iex
```

Elle télécharge CameraPro, l'installe pour votre compte et le démarre. Pas besoin d'être administrateur, et pas
d'alerte « Windows a protégé votre ordinateur » : rien ne passe par le navigateur. La même ligne met à jour.

Ensuite :

1. Dans le menu Démarrer, lancez **CameraPro, caméra virtuelle** et acceptez la demande de Windows. Ce raccourci
   installe la caméra que voient Teams, Zoom et Discord, et ouvre le port 8443 du pare-feu aux téléphones. Pas besoin
   d'installer OBS Studio : son pilote de caméra virtuelle est livré avec CameraPro (s'il est déjà installé, c'est le
   sien qui sert). Sans cette étape, CameraPro marche quand même : sources, scènes et lives.
2. Pour les lives, installez [FFmpeg](https://ffmpeg.org/) : `winget install Gyan.FFmpeg`.

Pour désinstaller :
`& ([scriptblock]::Create((irm https://raw.githubusercontent.com/tomDeprez/CameraPro/main/install.ps1))) -Uninstall`

**Autre voie : l'installeur classique.**
[CameraPro-Setup.exe](https://github.com/tomDeprez/CameraPro/releases/latest/download/CameraPro-Setup.exe) demande
les droits d'administrateur, installe la caméra virtuelle et ouvre le pare-feu. Il n'est pas signé : SmartScreen affiche « Windows a
protégé votre ordinateur », cliquez sur **Informations complémentaires** puis **Exécuter quand même**.

Si Windows refuse quand même de lancer CameraPro avec un message sur le **contrôle intelligent des applications**
(Smart App Control), c'est que ce réglage de Windows 11 bloque tout programme non signé : il n'y a pas d'autre
solution que de le désactiver (Sécurité Windows, Contrôle des applications et du navigateur).

**Mises à jour.** À chaque démarrage, la version installée regarde si une version plus récente est publiée ici et le
signale dans la régie. Relancer la ligne d'installation met à jour sans perdre vos réglages (ils sont dans
`%APPDATA%\CameraPro`).

CameraPro tourne sans fenêtre : la régie s'ouvre dans le navigateur, et le bouton **Quitter** l'arrête.

## Premier direct

1. Dans la régie, cliquez sur **Réglages et lien** d'une source et scannez le QR code avec le téléphone (même Wi-Fi).
2. Acceptez l'avertissement de certificat (il est auto-signé : les navigateurs exigent HTTPS pour ouvrir la caméra).
3. Dans votre logiciel de visio, choisissez la caméra **OBS Virtual Camera** (c'est le nom que porte le pilote,
   même sans OBS Studio).
4. Pour un live : collez le serveur RTMP et la clé de stream de la plateforme dans **Réglages**, puis **Lancer**.

## Depuis les sources

Prérequis : Windows 10 ou 11, [Python 3.12](https://www.python.org/downloads/), FFmpeg comme ci-dessus, et
[OBS Studio](https://obsproject.com/fr) pour sa caméra virtuelle (`build.py` prend son pilote pour le livrer avec
l'installeur ; OBS n'a pas besoin de tourner).

La caméra virtuelle livrée est le pilote d'OBS Studio, non modifié, sous licence GNU GPL version 2 : sa licence et
l'adresse de son code source sont dans le dossier `virtualcam` de l'installation.

```bat
git clone https://github.com/tomDeprez/CameraPro.git
cd CameraPro
start.bat
```

`start.bat` installe les dépendances au premier lancement, démarre le serveur et ouvre la régie sur
`http://localhost:8444`. Lancé ainsi, CameraPro ne cherche pas de mise à jour : `git pull` s'en charge.

Sans l'installeur, ouvrez vous-même le port 8443 du pare-feu (PowerShell en administrateur) :

```powershell
New-NetFirewallRule -DisplayName "CameraPro" -Direction Inbound -Protocol TCP -LocalPort 8443 -Action Allow
```

Pour fabriquer l'installeur : `.venv\Scripts\python build.py` (PyInstaller et
[Inno Setup](https://jrsoftware.org/isinfo.php) requis). Pour publier une version : changez `VERSION` dans
`server.py`, relancez `build.py`, puis
`gh release create v<VERSION> dist\CameraPro-Setup.exe --title "CameraPro <VERSION>" --generate-notes`.

## Comment ça marche

```mermaid
flowchart LR
    P["Téléphone<br>caméra + micro"] -- "H.264 matériel<br>WebSocket, Wi-Fi" --> S
    E["Autre PC<br>écran + son"] -- "H.264 matériel<br>WebSocket, réseau local" --> S
    S["CameraPro<br>décodage, source en direct"] --> V["OBS Virtual Camera<br>Teams, Zoom, Discord"]
    S --> F1["ffmpeg<br>1920 × 1080"] --> T["Twitch"]
    S --> F2["ffmpeg<br>1920 × 1080"] --> K["Kick"]
    S --> F3["ffmpeg<br>1080 × 1920"] --> TT["TikTok"]
    C["Chat Twitch + Kick<br>spectateurs"] --> R["Régie<br>localhost:8444"]
    S --> R
```

- Le téléphone encode avec WebCodecs (puce vidéo du téléphone), n'envoie des images clés qu'à la demande et saute des
  images plutôt que d'accumuler du retard.
- Chaque live a son propre `ffmpeg`, qui recadre l'image **native** de la source vers son format : un téléphone tenu
  en portrait remplit un live vertical en pleine définition.
- L'encodage des lives utilise la carte graphique quand elle le permet (Intel Quick Sync, NVIDIA NVENC, AMD AMF),
  sinon x264.

Mesuré sur un portable Intel Core Ultra 7 265U, trois lives 1080p à 30 images par seconde en même temps : aucune
image perdue, environ un cœur de processeur pour les trois encodeurs.

## Fichiers

| Fichier | Rôle |
|---|---|
| `server.py` | Serveur : sources, caméra virtuelle, son, lives, API de la régie |
| `scenes.py` | Scènes : plusieurs sources dessinées sur le canevas d'un live, formes et contours |
| `faces.py` | Suivi des visages (YuNet, via OpenCV) |
| `alerts.py` | Alertes : bannière au pseudo et jingles |
| `chat.py` | Chat, spectateurs et événements Twitch, Kick et TikTok |
| `streamlabs.py` | Ouverture d'un live TikTok par Streamlabs |
| `panel.html` | La régie (sur le PC, `localhost` uniquement) |
| `editor.js`, `editor.css` | L'éditeur de scènes de la régie |
| `index.html` | La page ouverte sur le téléphone ou sur l'autre PC |
| `start.bat` | Installation et lancement depuis les sources |
| `build.py`, `installer.iss` | Fabrication de l'exe (PyInstaller) et de l'installeur (Inno Setup) |
| `assets/make_art.py` | Dessine l'icône et les images de l'installeur |

## Limites connues

- Le chat, les spectateurs et les alertes TikTok passent par la bibliothèque non officielle
  [TikTokLive](https://github.com/isaackogan/TikTokLive), sans connexion à votre compte. Elle fait signer sa connexion
  par un service tiers (Euler Stream), qui reçoit votre pseudo TikTok et limite le nombre de connexions gratuites.
- Le chat et les compteurs Twitch et Kick passent par les points d'accès publics de leurs sites, non documentés : ils
  peuvent casser si une plateforme les modifie.
- Pour utiliser le son du téléphone comme micro dans un autre logiciel, il faut un câble audio virtuel comme
  [VB-CABLE](https://vb-audio.com/Cable/). Les lives, eux, reçoivent toujours le son.
- Les scènes sont dessinées par le processeur : comptez environ un demi-cœur par live en 1080p avec deux sources
  animées. Sans scène, un live coûte beaucoup moins (le recadrage est fait par `ffmpeg`).
- Les follows Twitch ne déclenchent pas d'alerte : Twitch ne les annonce qu'à une application connectée au compte.
- Les alertes Kick reposent sur des noms d'événements non documentés, jamais observés en direct ici.
- Le live TikTok par Streamlabs utilise les appels de Streamlabs Desktop, non documentés (repris du projet libre
  [StreamLabsTikTokStreamKeyGenerator](https://github.com/Loukious/StreamLabsTikTokStreamKeyGenerator)) : ils peuvent
  changer, et Streamlabs peut ne pas apprécier. Le jeton de connexion est gardé dans `settings.json`.
- CameraPro ne se fait pas passer pour TikTok LIVE Studio avec vos cookies TikTok : cette méthode demande de signer
  les requêtes par un service tiers payant et d'imiter les métadonnées de LIVE Studio, faute de quoi TikTok restreint
  la visibilité du live.
- Pas d'images, de textes ni de volume par source dans les scènes pour l'instant.
