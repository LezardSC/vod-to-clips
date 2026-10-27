export type Lang = "fr" | "en";

const fr = {
  appTitle: "VOD to Clips",
  language: "Langue",
  languageNote:
    "C'est aussi la langue de tes streams : les nouvelles VODs sont transcrites et leurs clips écrits dans cette langue. Une VOD déjà préparée garde la sienne.",
  cancel: "Annuler",
  details: "Détails",
  retry: "Réessayer",
  back: "Retour",
  send: "Envoyer",
  quota: "Quota Claude utilisé : {five} % (5 h), {seven} % (7 jours)",
  quotaNote:
    "Il faut au minimum l'abonnement Claude à 20 €/mois ; une longue VOD consomme beaucoup de messages, n'en abuse pas.",
  setupTitle: "Préparation",
  stepCopyProject: "Copie des fichiers de l'application…",
  stepDownloadFfmpeg: "Téléchargement de ffmpeg…",
  stepDownloadTwitchDownloader: "Téléchargement de TwitchDownloader…",
  stepSyncPython: "Installation de Python et des bibliothèques (plusieurs minutes)…",
  claudeMissing: "Claude Code n'est pas installé. Installe-le depuis <b>claude.com/claude-code</b>, puis reviens ici.",
  claudeInstalled: "J'ai installé Claude Code",
  claudeLoggedOut: "Claude Code n'est pas connecté. Clique, connecte-toi dans la fenêtre qui s'ouvre, puis reviens.",
  login: "Me connecter",
  loginDone: "C'est fait",
  vodTitle: "Choisis ta VOD",
  vodPick: "Choisir le fichier…",
  vodNone: "Aucun fichier",
  vodKind: "Vidéo",
  twitchLink: "Lien Twitch de la VOD (facultatif)",
  start: "Lancer",
  progressTitle: "Travail en cours",
  stepPrepare: "Analyse de la VOD",
  stepSelect: "Choix des moments",
  stepLayouts: "Détection du cadrage",
  stepValidate: "Aperçus",
  stepEdit: "Montage",
  stepSubtitles: "Sous-titres",
  stepRender: "Rendu des clips",
  replyPlaceholder: "Réponds à Claude…",
  validateTitle: "Valide les moments",
  validateSelection: "Valider et lancer le montage",
  chatPlaceholder: "Note générale pour Claude (facultatif) : une réponse, un nouveau moment…",
  changePlaceholder: "Un changement pour ce clip ?",
  sendChanges: "Demander un nouvel aperçu",
  previewPending: "Claude prépare le nouvel aperçu…",
  previewReady: "Le nouvel aperçu est prêt : regarde les clips ci-dessous, puis valide ou demande d'autres changements.",
  editingStarted:
    "Montage en cours : Claude prépare chaque clip (coupes, zooms, sous-titres), puis les vidéos sont rendues. Ça prend plusieurs minutes, tu peux laisser l'application tourner.",
  noMoments: "Aucun moment n'a passé la barre de qualité pour cette VOD.",
  layoutWarning: "Le cadrage automatique est peu sûr : regarde bien l'aperçu avant de garder ce moment.",
  openFolder: "Ouvrir le dossier",
  newVod: "Nouvelle VOD",
  resumeTitle: "Cette VOD a déjà été traitée",
  resumeClips: "Revoir les clips terminés",
  resumeMoments: "Revenir à l'aperçu des moments",
  resumeNew: "Tout recommencer",
  clipChangePlaceholder: "Un changement pour ce clip ?",
  sendClipChanges: "Envoyer les changements",
  finished: "Terminé",
  clipsReady: "Tes clips sont prêts.",
  newClipsReady: "Nouvelle version prête",
  noClips: "Aucun clip terminé à revoir pour cette VOD.",
  clipNotePlaceholder: "Autre chose pour Claude ?",
  clipsPending: "Claude met à jour les clips…",
};

const en: Record<keyof typeof fr, string> = {
  appTitle: "VOD to Clips",
  language: "Language",
  languageNote:
    "Also the language of your streams: new VODs are transcribed and their clips written in it. A VOD already prepared keeps its language.",
  cancel: "Cancel",
  details: "Details",
  retry: "Retry",
  back: "Back",
  send: "Send",
  quota: "Claude quota used: {five} % (5 h), {seven} % (7 days)",
  quotaNote:
    "You need at least the Claude 20 €/month subscription; a long VOD uses a lot of messages, don't overdo it.",
  setupTitle: "Setting up",
  stepCopyProject: "Copying the application files…",
  stepDownloadFfmpeg: "Downloading ffmpeg…",
  stepDownloadTwitchDownloader: "Downloading TwitchDownloader…",
  stepSyncPython: "Installing Python and its libraries (several minutes)…",
  claudeMissing: "Claude Code is not installed. Install it from <b>claude.com/claude-code</b>, then come back here.",
  claudeInstalled: "I installed Claude Code",
  claudeLoggedOut: "Claude Code is not logged in. Click, sign in in the window that opens, then come back.",
  login: "Sign in",
  loginDone: "Done",
  vodTitle: "Pick your VOD",
  vodPick: "Choose the file…",
  vodNone: "No file",
  vodKind: "Video",
  twitchLink: "Twitch link of the VOD (optional)",
  start: "Start",
  progressTitle: "Working",
  stepPrepare: "Analysing the VOD",
  stepSelect: "Choosing moments",
  stepLayouts: "Detecting the framing",
  stepValidate: "Previews",
  stepEdit: "Editing",
  stepSubtitles: "Subtitles",
  stepRender: "Rendering the clips",
  replyPlaceholder: "Reply to Claude…",
  validateTitle: "Validate the moments",
  validateSelection: "Validate and start editing",
  chatPlaceholder: "General note for Claude (optional): an answer, a new moment…",
  changePlaceholder: "A change for this clip?",
  sendChanges: "Ask for a new preview",
  previewPending: "Claude is preparing the new preview…",
  previewReady: "The new preview is ready: check the clips below, then validate or ask for more changes.",
  editingStarted:
    "Editing in progress: Claude prepares each clip (cuts, zooms, subtitles), then the videos are rendered. It takes several minutes, you can leave the app running.",
  noMoments: "No moment cleared the quality bar for this VOD.",
  layoutWarning: "The automatic framing is uncertain: check the preview carefully before keeping this moment.",
  openFolder: "Open the folder",
  newVod: "New VOD",
  resumeTitle: "This VOD was already worked on",
  resumeClips: "Review the finished clips",
  resumeMoments: "Back to the moment preview",
  resumeNew: "Start over",
  clipChangePlaceholder: "A change for this clip?",
  sendClipChanges: "Send changes",
  finished: "Finished",
  clipsReady: "Your clips are ready.",
  newClipsReady: "New version ready",
  noClips: "No finished clip to review for this VOD.",
  clipNotePlaceholder: "Anything else for Claude?",
  clipsPending: "Claude is updating the clips…",
};

export const dictionaries = { fr, en };
export type Key = keyof typeof fr;

let current: Lang = "en";
const listeners: Array<(lang: Lang) => void> = [];

/** French if the OS speaks French, English otherwise. */
export function detectLang(osLanguage: string | undefined): Lang {
  return osLanguage?.toLowerCase().startsWith("fr") ? "fr" : "en";
}

/** The language to start in: the saved one, else the OS one, which must then be saved. */
export function startupLang(stored: string | null, osLanguage: string | undefined): { lang: Lang; save: boolean } {
  if (stored === "fr" || stored === "en") return { lang: stored, save: false };
  return { lang: detectLang(osLanguage), save: true };
}

export function getLang(): Lang {
  return current;
}

export function setLang(lang: Lang): void {
  current = lang;
  document.documentElement.lang = lang;
  for (const listener of listeners) listener(lang);
}

export function onLangChange(listener: (lang: Lang) => void): void {
  listeners.push(listener);
}

export function t(key: Key, vars: Record<string, string | number> = {}): string {
  return dictionaries[current][key].replace(/\{(\w+)\}/g, (_, name) => String(vars[name] ?? `{${name}}`));
}
