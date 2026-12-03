import { t } from "../i18n";
import { open } from "@tauri-apps/plugin-dialog";
import { api } from "../api";
import { formatClock, parseClock, rangeProblem } from "../clock";

/** The last picked file and typed fields, so coming back after a failure does not start from scratch. */
let lastVod: string | null = null;
let lastDuration: number | null = null;
let lastTwitch = "";
let lastInstructions = "";
let lastFrom = "";
let lastTo = "";

const MAX_INSTRUCTIONS = 2000;

export function showVod(root: HTMLElement, onError: (message: string) => void): void {
  root.innerHTML = `<h2>${t("vodTitle")}</h2>
    <p><button id="pick">${t("vodPick")}</button> <span id="vod-name">${t("vodNone")}</span> <span id="vod-duration"></span></p>
    <p><label>${t("twitchLink")}<br><input id="twitch" type="url" placeholder="https://www.twitch.tv/videos/…"></label></p>
    <p><label>${t("instructionsLabel")}<br><textarea id="instructions" rows="3" maxlength="${MAX_INSTRUCTIONS}"
      placeholder="${t("instructionsPlaceholder")}"></textarea></label> <span id="instructions-count" class="count"></span></p>
    <p class="range">${t("rangeLabel")}
      <label>${t("rangeFrom")} <input id="from" class="clock" placeholder="H:MM:SS"></label>
      <label>${t("rangeTo")} <input id="to" class="clock" placeholder="H:MM:SS"></label>
      <span class="count">(${t("rangeHint")})</span></p>
    <p id="range-error" class="warn" hidden></p>
    <p id="first-run-note" class="hint">${t("firstRunNote")}</p>
    <p><button id="start" disabled>${t("start")}</button></p>
    <p class="note">${t("languageNote")}</p>`;
  let vod = lastVod;
  let duration = lastDuration;
  const field = <T extends HTMLElement>(id: string) => root.querySelector<T>(`#${id}`)!;
  const instructions = field<HTMLTextAreaElement>("instructions");
  const from = field<HTMLInputElement>("from");
  const to = field<HTMLInputElement>("to");
  const start = field<HTMLButtonElement>("start");
  const rangeError = field<HTMLParagraphElement>("range-error");
  field<HTMLInputElement>("twitch").value = lastTwitch;
  instructions.value = lastInstructions;
  from.value = lastFrom;
  to.value = lastTo;

  const showCount = () => {
    field("instructions-count").textContent = instructions.value ? `${instructions.value.length} / ${MAX_INSTRUCTIONS}` : "";
  };
  const showDuration = () => {
    field("vod-duration").textContent = duration === null ? "" : `(${t("vodDuration", { d: formatClock(duration) })})`;
  };
  instructions.addEventListener("input", showCount);
  showCount();
  if (vod) {
    field("vod-name").textContent = vod;
    showDuration();
    start.disabled = false;
  }
  field<HTMLButtonElement>("pick").onclick = async () => {
    const picked = await open({
      multiple: false,
      filters: [{ name: t("vodKind"), extensions: ["mp4", "mkv", "mov", "ts", "flv"] }],
    });
    if (typeof picked !== "string") return;
    if (picked !== vod) {
      // Instructions and range belong to one VOD: another file starts with them empty.
      instructions.value = from.value = to.value = lastInstructions = lastFrom = lastTo = "";
      rangeError.hidden = true;
      showCount();
    }
    vod = lastVod = picked;
    duration = lastDuration = null;
    field("vod-name").textContent = picked;
    showDuration();
    start.disabled = false;
    // Only a help for typing the range: without it, the factory still checks the range.
    const known = await api.vodDuration(picked).catch(() => null);
    if (vod === picked) {
      duration = lastDuration = known;
      showDuration();
    }
  };
  start.onclick = () => {
    if (!vod) return;
    const twitch = (lastTwitch = field<HTMLInputElement>("twitch").value.trim());
    lastInstructions = instructions.value;
    lastFrom = from.value;
    lastTo = to.value;
    const problem = rangeProblem(from.value, to.value, duration);
    rangeError.hidden = problem === null;
    rangeError.textContent = problem === null ? "" : t(problem);
    if (problem !== null) return;
    const bound = (text: string) => (text.trim() ? parseClock(text) : null);
    start.disabled = true;
    api
      .startJob(vod, twitch || null, instructions.value.trim() || null, bound(from.value), bound(to.value))
      .catch((e) => {
        start.disabled = false;
        onError(String(e));
      });
  };
}
