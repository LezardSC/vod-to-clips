import { convertFileSrc } from "@tauri-apps/api/core";
import { api, type Clip, type ClipEdit } from "../api";
import { type Key, t } from "../i18n";
import { PENDING, QUEUED, REFRESH, SHOWN, seconds, subtitlesTab, textTab, trimTab } from "./clipedit";
import { el, errorMessage, player, releaseVideos, roundParts } from "./dom";
import { type ChangeRequest, changeRequests } from "./validate";

/** One message for the whole review round; the skill's review mode applies it. */
export function clipChangeMessage(requests: ChangeRequest[], note: string): string {
  return `Clip changes: ${roundParts(requests, note)}.`;
}

type Card = {
  article: HTMLElement;
  clip: Clip;
  /** A manual edit or undo is rendering this clip, or a burst of Trim clicks waits for its render. */
  editing(): boolean;
  /** Subtitle changes wait in the Subtitles tab for "Apply": the screen sends nothing and finishes nothing meanwhile. */
  queued(): boolean;
  /** Shows `next` (the same clip after a render or an agent round) without rebuilding the tabs. */
  update(next: Clip): void;
  /** Loads the clip's video again (after it was released). */
  reload(): void;
  /** An agent round runs, or the review is finishing: no manual edit. */
  lock(locked: boolean): void;
};

const TABS: { name: string; label: Key }[] = [
  { name: "trim", label: "tabTrim" },
  { name: "subtitles", label: "tabSubtitles" },
  { name: "text", label: "tabText" },
  { name: "agent", label: "tabAgent" },
];

/** A clip with its tabs (Trim, Subtitles, Text, Ask the agent) and Undo; `changed` runs when it starts or stops rendering. */
function card(first: Clip, onInput: () => void, changed: () => void): Card {
  const clip = { ...first };
  let rendering = false;
  let screenLocked = false;

  const article = el("article", "moment");
  article.dataset.id = String(clip.id);
  const title = el("p", "moment-title");
  const undo = el("button", "undo", t("undo"));
  undo.type = "button";
  const head = el("div", "card-head");
  head.append(title, undo);

  let video = el("video");
  const change = el("textarea");
  change.dataset.id = String(clip.id);
  change.rows = 3;
  change.placeholder = t("clipChangePlaceholder");
  change.addEventListener("input", onInput);
  const agent = el("div", "pane agent");
  agent.append(change);

  const run = async (call: () => Promise<Clip>, words = false): Promise<boolean> => {
    if (article.classList.contains("locked") || article.classList.contains("trimming")) return false;
    // Subtitle changes wait: only their own Apply (a "words" edit) goes through.
    if (article.classList.contains("queued") && !words) return false;
    error.hidden = true;
    rendering = true;
    releaseVideos(article);
    sync();
    changed();
    try {
      const next = await call();
      rendering = false;
      update(next);
      return true;
    } catch (e) {
      // Nothing changed: the same clip, its video back, the card usable again.
      rendering = false;
      error.textContent = errorMessage(e);
      error.hidden = false;
      reload();
      sync();
      return false;
    } finally {
      changed();
    }
  };
  const apply = (edit: ClipEdit) => run(() => api.editClip(clip.id, edit), edit.op === "words");
  undo.onclick = () => void run(() => api.undoClip(clip.id));

  const panes = [trimTab(clip, apply), subtitlesTab(clip, apply), textTab(clip, apply), agent];
  const tabs = el("div", "tabs");
  const select = (index: number) => {
    panes.forEach((pane, i) => (pane.hidden = i !== index));
    tabs.querySelectorAll("button").forEach((b, i) => b.classList.toggle("current", i === index));
    panes[index].dispatchEvent(new Event(SHOWN));
  };
  TABS.forEach(({ name, label }, i) => {
    const b = el("button", undefined, t(label));
    b.type = "button";
    b.dataset.tab = name;
    b.onclick = () => select(i);
    tabs.append(b);
  });
  const status = el("p", "rendering waiting", t("rendering"));
  const error = el("p", "card-error");
  error.hidden = true;
  const editor = el("div", "editor");
  editor.append(tabs, ...panes, status, error);
  // A Trim burst waits for its render: the other edits and Undo wait for it (the screen keeps Send disabled).
  panes[0].addEventListener(PENDING, () => {
    article.classList.toggle("trimming", panes[0].classList.contains("pending"));
    sync();
    changed();
  });
  const waiting = el("p", "note", t("subsQueued"));
  waiting.hidden = true;
  editor.append(waiting);
  // Subtitle changes wait for "Apply": every other edit, Undo, Send and Finished wait for them.
  panes[1].addEventListener(QUEUED, () => {
    const queued = panes[1].classList.contains("queued");
    article.classList.toggle("queued", queued);
    waiting.hidden = !queued;
    sync();
    changed();
  });
  const media = el("div", "media");
  media.append(video, editor);
  const summary = el("p", "summary");
  article.append(head, media, summary);

  const sync = (clipChanged = false) => {
    const locked = rendering || screenLocked;
    article.classList.toggle("locked", locked);
    status.hidden = !rendering;
    undo.disabled = locked || article.classList.contains("trimming") || article.classList.contains("queued") || clip.undo === 0;
    change.disabled = screenLocked;
    for (const pane of panes) pane.dispatchEvent(new CustomEvent(REFRESH, { detail: { clip: clipChanged } }));
  };
  const reload = () => {
    // A revised clip rewrites the same file: the query keeps the WebView from showing the old one.
    const next = player(`${convertFileSrc(clip.file)}?v=${Date.now()}`);
    video.replaceWith(next);
    video = next;
  };
  const show = () => {
    title.textContent = `${clip.id}. ${clip.title} — ${seconds(clip.duration)}`;
    summary.textContent = clip.description;
    summary.hidden = !clip.description;
  };
  const update = (next: Clip) => {
    const same = (Object.keys(next) as (keyof Clip)[]).every((key) => clip[key] === next[key]);
    Object.assign(clip, next);
    show();
    // Always: the video was released for the render or the agent round, changed or not.
    reload();
    // Only a changed clip refreshes its tabs' content: an open word box of an untouched clip stays.
    sync(!same);
  };

  show();
  reload();
  select(0);
  sync();
  return {
    article,
    clip,
    editing: () => rendering || panes[0].classList.contains("pending"),
    queued: () => panes[1].classList.contains("queued"),
    update,
    reload,
    lock(locked) {
      screenLocked = locked;
      sync();
    },
  };
}

export type ReviewView = { say(text: string): void; setBusy(busy: boolean): void; setClips(clips: Clip[]): void };

export function showReview(
  root: HTMLElement,
  clips: Clip[],
  actions: {
    /** Rejects when the message did not reach Claude: the requests are put back. */
    send(text: string): Promise<unknown>;
    /** The review is finished (`api.finishReview` done): the clips as they are now. */
    finish(clips: Clip[]): void;
    /** `api.finishReview` failed: the review screen stays. */
    fail(error: unknown): void;
    cancel(): void;
  },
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
  let finishing = false;
  let round = false;
  /** The cards by clip id, in the order shown: built once per clip, updated in place. */
  let cards: Card[] = [];
  const agentBoxes = () => list.querySelectorAll<HTMLTextAreaElement>("textarea[data-id]");

  const sync = () => {
    const editing = cards.some((c) => c.editing() || c.queued());
    send.disabled =
      busy || finishing || editing || (changeRequests(list).length === 0 && note.value.trim() === "");
    finish.disabled = busy || finishing || editing;
  };
  const lock = () => {
    note.disabled = busy;
    // From Send on (`round`), before the busy phase arrives: a manual edit would only meet the busy backend.
    for (const c of cards) c.lock(busy || finishing || round);
    cancel.hidden = !busy;
    sync();
  };
  const draw = (next: Clip[]) => {
    const old = new Map(cards.map((c) => [c.clip.id, c]));
    cards = next.map((clip) => {
      const existing = old.get(clip.id);
      if (!existing) return card(clip, sync, sync);
      existing.update(clip);
      return existing;
    });
    list.replaceChildren(...(cards.length ? cards.map((c) => c.article) : [el("p", "empty", t("noClips"))]));
    lock();
  };
  note.addEventListener("input", sync);
  cancel.onclick = () => actions.cancel();
  finish.onclick = () => {
    if (finish.disabled) return;
    finishing = true;
    lock();
    releaseVideos(root);
    api.finishReview().then(
      () => actions.finish(cards.map((c) => ({ ...c.clip }))),
      (e: unknown) => {
        finishing = false;
        for (const c of cards) c.reload();
        lock();
        actions.fail(e);
      },
    );
  };
  const submit = () => {
    if (send.disabled) return;
    const message = clipChangeMessage(changeRequests(list), note.value.trim());
    const written = new Map([...agentBoxes()].map((box) => [box.dataset.id, box.value]));
    const noted = note.value;
    releaseVideos(root);
    for (const box of agentBoxes()) box.value = "";
    note.value = "";
    round = true;
    pending.hidden = false;
    notice.hidden = true;
    reply.replaceChildren();
    details.hidden = true;
    details.open = false;
    lock();
    actions.send(message).catch(() => {
      // Nothing was sent: show the clips again with what the streamer wrote.
      round = false;
      pending.hidden = true;
      for (const c of cards) c.reload();
      for (const box of agentBoxes()) box.value = written.get(box.dataset.id) ?? "";
      note.value = noted;
      lock();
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
      if (busy || !round) return lock();
      round = false;
      lock();
      pending.hidden = true;
      status.textContent = t("newClipsReady");
      notice.hidden = false;
      details.open = reply.textContent!.includes("?");
      window.scrollTo({ top: 0, behavior: "smooth" });
    },
  };
}
