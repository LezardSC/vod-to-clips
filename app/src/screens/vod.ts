import { t } from "../i18n";
import { open } from "@tauri-apps/plugin-dialog";
import { api } from "../api";

/** The last picked file and link, so coming back after a failure does not start from scratch. */
let lastVod: string | null = null;
let lastTwitch = "";

export function showVod(root: HTMLElement, onError: (message: string) => void): void {
  root.innerHTML = `<h2>${t("vodTitle")}</h2>
    <p><button id="pick">${t("vodPick")}</button> <span id="vod-name">${t("vodNone")}</span></p>
    <p><label>${t("twitchLink")}<br><input id="twitch" type="url" placeholder="https://www.twitch.tv/videos/…"></label></p>
    <p><button id="start" disabled>${t("start")}</button></p>
    <p class="note">${t("languageNote")}</p>`;
  let vod = lastVod;
  root.querySelector<HTMLInputElement>("#twitch")!.value = lastTwitch;
  const start = root.querySelector<HTMLButtonElement>("#start")!;
  if (vod) {
    root.querySelector("#vod-name")!.textContent = vod;
    start.disabled = false;
  }
  root.querySelector<HTMLButtonElement>("#pick")!.onclick = async () => {
    const picked = await open({
      multiple: false,
      filters: [{ name: t("vodKind"), extensions: ["mp4", "mkv", "mov", "ts", "flv"] }],
    });
    if (typeof picked !== "string") return;
    vod = lastVod = picked;
    root.querySelector("#vod-name")!.textContent = picked;
    start.disabled = false;
  };
  start.onclick = () => {
    if (!vod) return;
    const twitch = (lastTwitch = root.querySelector<HTMLInputElement>("#twitch")!.value.trim());
    start.disabled = true;
    api.startJob(vod, twitch || null).catch((e) => {
      start.disabled = false;
      onError(String(e));
    });
  };
}
