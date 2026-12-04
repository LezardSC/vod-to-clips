<p align="center"><img src="assets/logo-256.png" alt="Logo de VOD to Clips" width="180"></p>

# VOD to Clips

*[English version](README.md)*

Transforme une VOD Twitch en clips verticaux pour TikTok / Instagram Reels. Tu choisis une VOD, Claude propose les moments qui valent un clip, tu gardes ceux qui te plaisent, et l'appli les monte : cadrage vertical 1080×1920, sous-titres, une accroche, des zooms sur tes réactions, des messages du chat en pop-up. Tu récupères des clips prêts à poster.

C'est une appli Windows et Linux (Ubuntu/Debian) qui pilote [Claude Code](https://claude.com/claude-code) avec ton propre abonnement Claude. Tout le reste (transcription, travail sur la vidéo) tourne sur ton PC.

> Marche pour les streams en **français ou en anglais**. L'appli parle les deux.

## Comment ça marche

1. **Choisis ta VOD**, le fichier vidéo enregistré par OBS, et colle son lien Twitch si tu l'as. Le lien ramène le chat, qui aide à trouver les moments et permet d'afficher des messages du chat dans les clips. Tu peux aussi donner une première consigne à l'IA (« plutôt les moments drôles », « concentre-toi sur la partie Elden Ring ») et ne traiter qu'une partie de la VOD (« de 3:00:00 à la fin ») : seule cette partie est transcrite, ce qui fait gagner du temps.

   ![Choisir la VOD](docs/screenshots/pick-vod.png)

2. **L'appli travaille la VOD** : elle extrait l'audio, le transcrit avec Whisper (sur ta carte NVIDIA si tu en as une), télécharge le chat et le cale sur la vidéo, puis Claude lit toute la timeline et cherche les moments : pauses blague, grosses réactions, histoires perso, moments de jeu. Seuls les moments qui passent la barre sont proposés, parfois aucun.

   ![Travail sur la VOD](docs/screenshots/progress.png)

3. **Valide les moments.** Pour chacun tu as un aperçu vidéo, une image du cadrage vertical, l'accroche proposée et un court résumé. Coche ceux à garder, et demande des changements avec tes mots : « commence le 3 dix secondes plus tôt », « sur le 2 la caméra est en bas à gauche ».

4. **Récupère tes clips** dans `Vidéos/clips/<date>/` :
   - `01_titre.mp4` : le clip.

Les clips font 90 secondes au plus, avec du contexte avant la réaction pour qu'ils se comprennent tout seuls.

## Ce qu'il te faut

- **Windows 10 ou 11**, 64 bits, avec **le Contrôle intelligent des applications (Smart App Control) désactivé** pour l'instant (voir [plus bas](#windows-bloque-linstallateur)),
  ou **Ubuntu 24.04+ / Debian 13+**, 64 bits, avec un bureau. Les autres distributions Linux ne sont pas encore prises en charge : [ouvre une issue](https://github.com/LezardSC/vod-to-clips/issues) si tu veux la tienne.
- **Un abonnement Claude**, Pro (20 $/mois) au minimum. Une longue VOD consomme beaucoup de messages : l'appli affiche ta consommation Claude en haut pour que tu la surveilles.
- Une **carte graphique NVIDIA** est conseillée : la transcription est bien plus rapide dessus. Sans, elle tourne sur le processeur.
- Une connexion internet au premier lancement, et quelques Go d'espace disque pour les outils et les modèles.

Tu n'as pas besoin d'installer Python, ffmpeg ou quoi que ce soit d'autre toi-même.

## Installation

> [!IMPORTANT]
> **Pour l'instant tu dois désactiver le Contrôle intelligent des applications de Windows avant d'installer, sinon Windows bloque l'installateur.** L'appli n'est pas encore signée. Voir [Windows bloque l'installateur](#windows-bloque-linstallateur) pour savoir comment, et ce que ça implique.

1. Télécharge `VOD to Clips_x.y.z_x64-setup.exe` depuis la [dernière release](https://github.com/LezardSC/vod-to-clips/releases/latest).
2. Lance-le. Pas besoin de droits administrateur : l'appli s'installe pour ton compte uniquement.
3. Au premier lancement, l'appli télécharge ses outils (ffmpeg, Python et ses bibliothèques, TwitchDownloader, le modèle de transcription). Compte quelques minutes.

   ![Premier lancement](docs/screenshots/setup.png)

4. Si Claude Code n'est pas installé, l'appli t'explique comment faire, puis te demande de te connecter avec ton compte Claude.

### Linux

1. Télécharge `VOD to Clips_x.y.z_amd64.deb` depuis la [dernière release](https://github.com/LezardSC/vod-to-clips/releases/latest).
2. Installe-le depuis le dossier où tu l'as téléchargé : `sudo apt install ./VOD*_amd64.deb`. Ça installe aussi ffmpeg et les codecs vidéo dont l'appli a besoin, depuis ta distribution.
3. Lance *VOD to Clips* depuis le menu des applications. Le premier lancement télécharge le reste des outils, comme sur Windows.

### Windows bloque l'installateur

L'installateur n'est pas encore signé. Sur Windows 11, le **Contrôle intelligent des applications** bloque les applis non signées, sans bouton « exécuter quand même ». Pour installer VOD to Clips, il faut le désactiver : *Sécurité Windows → Contrôle des applications et du navigateur → Paramètres du Contrôle intelligent des applications → Désactivé*.

Sache ce que ça veut dire : Windows arrête de bloquer les applis inconnues en général, pas seulement celle-ci, et sur certaines versions de Windows on ne peut pas le réactiver sans réinstaller Windows. C'est à toi de voir.

Si tu vois seulement la fenêtre bleue SmartScreen (« Windows a protégé votre ordinateur »), clique sur *Informations complémentaires → Exécuter quand même*.

## Langue

L'appli est en anglais, ou en français si ton système est en français. Tu peux changer entre deux VODs avec le menu en haut à droite.

Ce réglage est aussi **la langue dans laquelle tu streames** : une nouvelle VOD est transcrite dans cette langue, et ses clips (sous-titres, accroches, titres, descriptions) sont écrits dans cette langue. Une VOD déjà préparée garde la langue dans laquelle elle a été préparée, donc change avant de lancer une nouvelle VOD.

## Astuces pour de meilleurs clips

**Enregistre ton micro sur sa propre piste audio** dans OBS. L'appli distingue alors ta voix de celle du contenu, ce qui aide à repérer les pauses blague et garde les voix du contenu hors de tes sous-titres :

1. *Paramètres → Sortie → Mode de sortie* : **Avancé**.
2. Onglet *Enregistrement* → *Piste audio* : coche **1** et **2**.
3. *Mélangeur audio* → engrenage → *Propriétés audio avancées* : le micro sur les pistes **1 et 2**, toutes les autres sources sur la piste **1** seulement.
4. Format d'enregistrement : MKV ou MP4 fragmenté.

**Lance-la peu après ton stream.** Twitch supprime les VODs au bout de quelques semaines, et le chat part avec.

## Vie privée

VOD to Clips envoie la transcription de ta VOD, les messages du chat et des captures de la vidéo à Anthropic, via ta propre session Claude Code, pour que Claude choisisse et monte les moments ([politique de confidentialité d'Anthropic](https://www.anthropic.com/legal/privacy)). Au premier lancement, elle télécharge ses outils et modèles depuis GitHub, PyPI et Hugging Face. Rien d'autre ne quitte ton PC : la vidéo elle-même est traitée en local.

## Désinstallation

Désinstalle *VOD to Clips* depuis *Paramètres → Applications*. Pour supprimer aussi ce que l'appli a téléchargé au premier lancement, supprime `%LOCALAPPDATA%\com.clipfactory.app`. Tes clips restent dans `Vidéos\clips` jusqu'à ce que tu les supprimes.

Sur Linux : `sudo apt remove vod-to-clips`, puis supprime `~/.local/share/com.clipfactory.app` pour les outils téléchargés. Tes clips restent dans `~/Vidéos/clips`.

## Pour les développeurs

La documentation développeur (architecture, lancer depuis les sources, tests, build de l'installateur, ajouter une langue) est dans le [README en anglais](README.md#for-developers).

## Licence

[MIT](LICENSE).

Logo © Hordake (https://www.instagram.com/horzeau_/), utilisé avec sa permission. Tous droits réservés : le logo n'est pas couvert par la licence MIT, un fork doit donc en utiliser un autre. Voir [`assets/README.md`](assets/README.md).
