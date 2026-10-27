import { convertFileSrc } from "@tauri-apps/api/core";
import { type Clip } from "../api";
import { t } from "../i18n";
import { type ChangeRequest, changeRequests } from "./validate";

/** One message for the whole review round; the skill's review mode applies it. */
export function clipChangeMessage(requests: ChangeRequest[], note: string): string {
  const parts = requests.map((r) => `[${r.id}] ${r.text}`);
  if (note) parts.push(`[note] ${note}`);
  return `Clip changes: ${parts.join("; ")}.`;
}

/** Frees the files: a video the WebView still holds open cannot be overwritten by the next render. */
export function releaseVideos(root: ParentNode): void {
  for (const video of root.querySelectorAll("video")) {
    video.pause();
    video.removeAttribute("src");
    video.load();
  }
}

function el<K extends keyof HTMLElementTagNameMap>(tag: K, className?: string, text?: string) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function card(c: Clip, onInput: () => void): HTMLElement {
  const title = el("p", "moment-title");
  title.append(`${c.id}. ${c.title} — ${Math.round(c.duration)} s`);

  // A revised clip rewrites the same file: the query keeps the WebView from showing the old one.
  const video = el("video");
  video.controls = true;
  video.preload = "metadata";
  video.setAttribute("controlsList", "nofullscreen nodownload noplaybackrate noremoteplayback");
  video.disablePictureInPicture = true;
  video.src = `${convertFileSrc(c.file)}?v=${Date.now()}`;

  const change = el("textarea");
  change.dataset.id = String(c.id);
  change.rows = 3;
  change.placeholder = t("clipChangePlaceholder");
  change.addEventListener("input", onInput);

  const media = el("div", "media");
  media.append(video, change);
  const article = el("article", "moment");
  article.append(title, media);
  if (c.description) article.append(el("p", "summary", c.description));
  return article;
}

export type ReviewView = { say(text: string): void; setBusy(busy: boolean): void; setClips(clips: Clip[]): void };

export function showReview(
  root: HTMLElement,
  clips: Clip[],
  /** `send` rejects when the message did not reach Claude: the requests are put back. */
  actions: { send(text: string): Promise<unknown>; finish(): void; cancel(): void },
): ReviewView {
  root.innerHTML = `<h2>${t("resumeClips")}</h2>
    <div class="notice" hidden><p></p><details hidden><summary>${t("details")}</summary><div class="reply"></div></details></div>
    <div class="moments"></div>
    <div class="chat"><p class="pending waiting" hidden>${t("clipsPending")}</p>
    <form><input name="note" placeholder="${t("clipNotePlaceholder")}" autocomplete="off">
    <button id="send-clips" type="button" disabled>${t("sendClipChanges")}</button>
    <button id="finish" type="button">${t("finished")}</button>
    <button id="cancel" type="button" hidden>${t("cancel")}</button></form></div>`;
  const list = root.querySelector<HTMLElement>(".moments")!;
  const form = root.querySelector("form")!;
  const note = form.elements.namedItem("note") as HTMLInputElement;
  const send = root.querySelector<HTMLButtonElement>("#send-clips")!;
  const finish = root.querySelector<HTMLButtonElement>("#finish")!;
  const cancel = root.querySelector<HTMLButtonElement>("#cancel")!;
  const notice = root.querySelector<HTMLElement>(".notice")!;
  const status = notice.querySelector("p")!;
  const details = notice.querySelector("details")!;
  const reply = notice.querySelector(".reply")!;
  const pending = root.querySelector<HTMLElement>(".pending")!;
  let busy = false;
  let round = false;
  let shown = clips;

  const sync = () => {
    send.disabled = busy || (changeRequests(list).length === 0 && note.value.trim() === "");
  };
  const lock = () => {
    for (const control of root.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>("input, textarea"))
      control.disabled = busy;
    finish.disabled = busy;
    cancel.hidden = !busy;
  };
  const draw = (next: Clip[]) => {
    shown = next;
    list.replaceChildren(...(next.length ? next.map((c) => card(c, sync)) : [el("p", "empty", t("noClips"))]));
    lock();
    sync();
  };
  note.addEventListener("input", sync);
  cancel.onclick = () => actions.cancel();
  finish.onclick = () => {
    releaseVideos(root);
    actions.finish();
  };
  const submit = () => {
    if (send.disabled) return;
    const message = clipChangeMessage(changeRequests(list), note.value.trim());
    const written = new Map([...list.querySelectorAll("textarea")].map((box) => [box.dataset.id, box.value]));
    const noted = note.value;
    releaseVideos(root);
    for (const box of list.querySelectorAll("textarea")) box.value = "";
    note.value = "";
    round = true;
    pending.hidden = false;
    notice.hidden = true;
    reply.replaceChildren();
    details.hidden = true;
    details.open = false;
    actions.send(message).catch(() => {
      // Nothing was sent: show the clips again with what the streamer wrote.
      round = false;
      pending.hidden = true;
      draw(shown);
      for (const box of list.querySelectorAll("textarea")) box.value = written.get(box.dataset.id) ?? "";
      note.value = noted;
      sync();
    });
  };
  send.onclick = submit;
  form.onsubmit = (e) => {
    e.preventDefault();
    submit();
  };
  draw(clips);
  return {
    setClips: draw,
    say(text) {
      if (!round) return;
      // A round that renders has two turns (the changes, then "updated"): keep both; the next round clears them.
      reply.append(el("p", "claude", text));
      details.hidden = false;
    },
    setBusy(next) {
      busy = next;
      lock();
      sync();
      if (busy || !round) return;
      round = false;
      pending.hidden = true;
      status.textContent = t("newClipsReady");
      notice.hidden = false;
      details.open = reply.textContent!.includes("?");
      window.scrollTo({ top: 0, behavior: "smooth" });
    },
  };
}
