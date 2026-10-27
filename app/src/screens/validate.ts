import { t } from "../i18n";
import { convertFileSrc } from "@tauri-apps/api/core";

export type Moment = {
  id: number;
  type: string;
  type_label: string;
  hook: string;
  summary: string;
  excerpt: string;
  start: number;
  end: number;
  when: string;
  low_confidence: boolean;
  preview: string;
  still: string | null;
  debug: string | null;
};

export type ChangeRequest = { id: number; text: string };

export function selectedIds(root: ParentNode): number[] {
  return [...root.querySelectorAll<HTMLInputElement>("input[type=checkbox]")]
    .filter((box) => box.checked)
    .map((box) => Number(box.value));
}

/** The non-empty change boxes, in card order. */
export function changeRequests(root: ParentNode): ChangeRequest[] {
  return [...root.querySelectorAll<HTMLTextAreaElement>("textarea[data-id]")]
    .map((box) => ({ id: Number(box.dataset.id), text: box.value.trim() }))
    .filter((r) => r.text);
}

export function selectionMessage(ids: number[]): string {
  return `keep ${ids.join(", ")}`;
}

/** One message for every change of the round; the skill's GUI mode applies it and shows the moments again. */
export function changeMessage(kept: number[], requests: ChangeRequest[], note: string): string {
  const parts = requests.map((r) => `[${r.id}] ${r.text}`);
  if (note) parts.push(`[note] ${note}`);
  return `Changes: ${parts.join("; ")}. Keeping for now: ${kept.length ? kept.join(", ") : "none"}.`;
}

function el<K extends keyof HTMLElementTagNameMap>(tag: K, className?: string, text?: string) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function card(m: Moment, checked: boolean, onChange: () => void): HTMLElement {
  const box = el("input");
  box.type = "checkbox";
  box.value = String(m.id);
  box.checked = checked;
  box.addEventListener("change", onChange);

  const title = el("label", "moment-title");
  title.append(box, ` ${m.id}. ${m.type_label} — ${m.when} — `, el("strong", undefined, m.hook));

  // A moved moment rewrites the same files: the query keeps the WebView from showing the old ones.
  const fresh = `?v=${Date.now()}`;
  const video = el("video");
  video.controls = true;
  video.preload = "metadata";
  // Fewer buttons in the control bar, so a click on the picture plays instead of hitting one.
  video.setAttribute("controlsList", "nofullscreen nodownload noplaybackrate noremoteplayback");
  video.disablePictureInPicture = true;
  video.src = convertFileSrc(m.preview) + fresh;

  const media = el("div", "media");
  media.append(video);
  // The vertical render sits next to the extract instead of being its poster.
  if (m.still) {
    const still = el("img", "still");
    still.src = convertFileSrc(m.still) + fresh;
    still.alt = "";
    media.append(still);
  }
  const change = el("textarea");
  change.dataset.id = String(m.id);
  change.rows = 3;
  change.placeholder = t("changePlaceholder");
  change.addEventListener("input", onChange);
  media.append(change);

  const article = el("article", "moment");
  article.append(title);
  if (m.low_confidence) article.append(el("p", "warn", t("layoutWarning")));
  article.append(media);
  if (m.summary) article.append(el("p", "summary", m.summary));
  if (m.excerpt) article.append(el("blockquote", undefined, m.excerpt));
  return article;
}

/** Enables `validate` while something is checked or asked, and names (and colors) what it will do. */
function syncValidate(root: ParentNode, validate: HTMLButtonElement, note = ""): void {
  const asking = changeRequests(root).length > 0 || note !== "";
  validate.disabled = !asking && selectedIds(root).length === 0;
  validate.textContent = asking ? t("sendChanges") : t("validateSelection");
  validate.classList.toggle("changes", asking);
}

/** Fills `root` with the moment list; `validate` is enabled only while something is checked or asked. */
export function renderMoments(
  root: HTMLElement,
  validate: HTMLButtonElement,
  moments: Moment[],
  onChange: (ids: number[]) => void,
  checked: ReadonlySet<number> = new Set(),
): void {
  const refresh = () => {
    syncValidate(root, validate);
    onChange(selectedIds(root));
  };
  root.replaceChildren(
    ...(moments.length
      ? moments.map((m) => card(m, checked.has(m.id), refresh))
      : [el("p", "empty", t("noMoments"))]),
  );
  syncValidate(root, validate);
}

/**
 * The moments of the next round: after a change round only the kept ones (checked or asked
 * about) come back, plus the ones that did not exist yet (a moment added on request).
 */
export function nextRound(moments: Moment[], kept: ReadonlySet<number> | null, seen: ReadonlySet<number>): Moment[] {
  if (!kept) return moments;
  return moments.filter((m) => kept.has(m.id) || !seen.has(m.id));
}

export type ValidateView = { setMoments(moments: Moment[]): void; say(text: string): void; setBusy(busy: boolean): void };

export function showValidate(
  root: HTMLElement,
  actions: { confirm(ids: number[]): void; send(text: string): void; cancel(): void },
): ValidateView {
  root.innerHTML = `<h2>${t("validateTitle")}</h2>
    <div class="notice" hidden><p></p><details hidden><summary>${t("details")}</summary><div class="reply"></div></details></div>
    <div class="moments"></div>
    <div class="chat"><div class="log"></div><p class="pending waiting" hidden>${t("previewPending")}</p>
    <form><input name="text" placeholder="${t("chatPlaceholder")}" autocomplete="off">
    <button id="validate" disabled>${t("validateSelection")}</button> <button id="cancel" type="button" hidden>${t("cancel")}</button></form></div>`;
  const list = root.querySelector<HTMLElement>(".moments")!;
  const validate = root.querySelector<HTMLButtonElement>("#validate")!;
  const form = root.querySelector("form")!;
  const note = form.elements.namedItem("text") as HTMLInputElement;
  const log = root.querySelector(".log")!;
  const cancel = root.querySelector<HTMLButtonElement>("#cancel")!;
  const notice = root.querySelector<HTMLElement>(".notice")!;
  const status = notice.querySelector("p")!;
  const details = notice.querySelector("details")!;
  const reply = notice.querySelector(".reply")!;
  const pending = root.querySelector<HTMLElement>(".pending")!;
  let kept: Set<number> | null = null;
  let seen = new Set<number>();
  let checkAll = false;
  let busy = false;
  /** A change round was sent and Claude has not finished it yet. */
  let round = false;

  const lock = () => {
    for (const control of root.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>("input, textarea"))
      control.disabled = busy;
  };
  const sync = () => {
    syncValidate(list, validate, note.value.trim());
    if (busy) validate.disabled = true;
  };
  list.addEventListener("input", sync);
  list.addEventListener("change", sync);
  note.addEventListener("input", sync);
  cancel.onclick = () => actions.cancel();
  form.onsubmit = (e) => {
    e.preventDefault();
    if (validate.disabled) return;
    const ids = selectedIds(list);
    const requests = changeRequests(list);
    const text = note.value.trim();
    if (!requests.length && !text) {
      actions.confirm(ids);
      return;
    }
    const message = changeMessage(ids, requests, text);
    const keep = new Set([...ids, ...requests.map((r) => r.id)]);
    // A note alone (an answer to Claude) with nothing chosen yet keeps every moment.
    kept = keep.size ? keep : kept;
    checkAll = keep.size > 0;
    note.value = "";
    for (const box of list.querySelectorAll("textarea")) box.value = "";
    round = true;
    // The wait is said by the button the streamer just clicked, not at the top of the page.
    pending.hidden = false;
    notice.hidden = true;
    reply.replaceChildren();
    details.hidden = true;
    details.open = false;
    actions.send(message);
  };
  return {
    setMoments(moments) {
      const shown = nextRound(moments, kept, seen);
      seen = new Set(moments.map((m) => m.id));
      const checked = checkAll ? new Set(shown.map((m) => m.id)) : new Set(selectedIds(list));
      checkAll = false;
      renderMoments(list, validate, shown, () => {}, checked);
      lock();
      sync();
    },
    say(text) {
      // Only Claude's last message of a turn counts: the earlier ones narrate its work.
      // Its account of a round is detail: the notice says what matters.
      if (!round) {
        // Tucked away too, unless it asks something: the streamer must answer a question.
        const said = el("details");
        said.append(el("summary", undefined, t("details")), el("p", "claude", text));
        said.open = text.includes("?");
        return void log.replaceChildren(said);
      }
      reply.replaceChildren(el("p", "claude", text));
      details.hidden = false;
    },
    setBusy(next) {
      busy = next;
      lock();
      cancel.hidden = !busy;
      sync();
      if (busy || !round) return;
      round = false;
      pending.hidden = true;
      status.textContent = t("previewReady");
      notice.hidden = false;
      // A question must be seen, since the next round waits for its answer.
      details.open = reply.textContent!.includes("?");
      window.scrollTo({ top: 0, behavior: "smooth" });
    },
  };
}
