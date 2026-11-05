import { api, type Clip, type ClipEdit, type Cue, type WordAction } from "../api";
import { type Key, t } from "../i18n";
import { el, errorMessage } from "./dom";

/** Applies one manual edit to the card's clip: resolves `true` once the clip is rendered again, `false` on an error
 * (the card shows it). */
export type Apply = (edit: ClipEdit) => Promise<boolean>;

/** Seconds per Trim button; "+" on Start starts later (shorter), "+" on End ends later (longer). */
export const TRIM_STEPS = [-0.5, -0.1, 0.1, 0.5];
/** One render for a burst of Trim clicks: it starts this long after the last one. */
export const TRIM_DEBOUNCE_MS = 1000;

/**
 * Events the card sends a tab: `shown` when the tab is selected, `refresh` after the clip changed or the card was
 * locked or unlocked. A tab reads the card's clip object, which the card updates in place, and its lock from the
 * `.locked` class of the card.
 */
export const SHOWN = "tab-shown";
export const REFRESH = "tab-refresh";
/** Sent (bubbling) by the Trim tab when a burst of clicks starts or stops waiting for its render (class `pending`). */
export const PENDING = "trim-pending";
/** Sent (bubbling) by the Subtitles tab when its queue of word edits gains or loses its first edit (class `queued`). */
export const QUEUED = "subs-queued";

export const seconds = (s: number) => `${s.toFixed(1)} s`;

/**
 * Whether the card of `node` takes no edit: it renders, an agent round runs (class `locked`), or a burst of Trim
 * clicks waits for its render (class `trimming`: only the Trim tab stays usable, so the burst is never dropped).
 */
const locked = (node: Element) =>
  node.closest(".locked") !== null ||
  (!node.classList.contains("trim") && node.closest(".trimming") !== null) ||
  // Queued subtitle changes: only the Subtitles tab (to apply or discard them) stays usable.
  (!node.classList.contains("subtitles") && node.closest(".queued") !== null);

function button(label: string, onClick: () => void): HTMLButtonElement {
  const b = el("button", undefined, label);
  b.type = "button";
  b.onclick = onClick;
  return b;
}

/** The Trim tab also serves the validation screen's moments: all it reads is the length. */
export function trimTab(clip: Pick<Clip, "duration">, apply: Apply): HTMLElement {
  const pane = el("div", "pane trim");
  const pending = { start: 0, end: 0 };
  let timer: ReturnType<typeof setTimeout> | undefined;
  let waiting = false;
  const length = el("p", "length");
  const buttons: HTMLButtonElement[] = [];
  pane.append(el("p", "note", t("trimHelp")));

  const preview = () => {
    // A burst waiting for its render counts as an edit under way (the screen keeps the round's send disabled).
    if (pane.classList.toggle("pending", timer !== undefined) !== waiting) {
      waiting = !waiting;
      pane.dispatchEvent(new Event(PENDING, { bubbles: true }));
    }
    const now = seconds(clip.duration);
    length.textContent =
      pending.start || pending.end ? `${now} → ${seconds(clip.duration - pending.start + pending.end)}` : now;
  };
  const flush = async () => {
    timer = undefined;
    const { start, end } = pending;
    pending.start = pending.end = 0;
    preview();
    if (start || end) await apply({ op: "trim", start, end }); // one edit: one render, one undo step
  };
  for (const edge of ["start", "end"] as const) {
    const row = el("div", "row");
    row.append(el("span", "label", t(edge === "start" ? "trimStart" : "trimEnd")));
    for (const step of TRIM_STEPS) {
      const b = button(`${step > 0 ? "+" : "−"}${Math.abs(step)}`, () => {
        // "−" shortens on both edges: a shorter clip starts later, so Start moves against the sign.
        const move = edge === "start" ? -step : step;
        // Rounded: +0.1 five times then -0.5 is no change, not 1e-16 of one.
        pending[edge] = Math.round((pending[edge] + move) * 100) / 100;
        clearTimeout(timer);
        timer = pending.start || pending.end ? setTimeout(() => void flush(), TRIM_DEBOUNCE_MS) : undefined;
        preview();
      });
      b.dataset.edge = edge;
      b.dataset.step = String(step);
      buttons.push(b);
      row.append(b);
    }
    pane.append(row);
  }
  pane.append(length);
  pane.addEventListener(REFRESH, () => {
    for (const b of buttons) b.disabled = locked(pane);
    preview();
  });
  preview();
  return pane;
}

/** The actions the word box offers for `cue`, in order. */
function wordActions(cue: Cue, voices: boolean): { action: WordAction; label: Key; text?: boolean }[] {
  if (cue.state === "dropped") return [{ action: "reset", label: "wordRestore" }];
  const censored = cue.state === "censored" || (cue.state === "fixed" && cue.text.includes("*"));
  return [
    { action: "fix", label: "wordFix", text: true },
    ...(cue.state === "auto" || censored ? [] : [{ action: "censor" as const, label: "wordCensor" as const }]),
    // The automatic list cannot be undone from here.
    ...(censored ? [{ action: "uncensor" as const, label: "wordUncensor" as const }] : []),
    { action: "drop", label: "wordRemove" },
    { action: "add_before", label: "wordAddBefore", text: true },
    { action: "add_after", label: "wordAddAfter", text: true },
    // Switches the highlight colour; hidden with a separate mic track (every word is the streamer's).
    ...(voices
      ? [
          cue.voice === "streamer"
            ? { action: "set_content" as const, label: "wordSetContent" as const }
            : { action: "set_streamer" as const, label: "wordSetStreamer" as const },
        ]
      : []),
    ...(cue.streamer ? [{ action: "reset" as const, label: "wordReset" as const }] : []),
  ];
}

export function subtitlesTab(clip: Clip, apply: Apply): HTMLElement {
  const pane = el("div", "pane subtitles");
  const words = el("div", "words");
  const box = el("div", "word-box");
  box.hidden = true;
  const failed = el("p", "error");
  failed.hidden = true;
  pane.append(words, box, failed);
  const note = el("p", "note");
  note.hidden = true;
  pane.append(note);
  /** Word edits waiting for "Apply": sent together, in this order, as one edit (one render, one undo step). */
  let queue: { op: "word"; at: number; action: WordAction; text?: string }[] = [];
  const bar = el("div", "queue-bar");
  bar.hidden = true;
  const applyQueue = button("", () => {
    const edits = queue;
    void apply({ op: "words", edits }).then((ok) => {
      if (ok && queue === edits) clearQueue(); // on an error the queue stays, to be corrected or discarded
    });
  });
  const discard = button(t("discardSubs"), () => clearQueue());
  bar.append(applyQueue, discard);
  pane.append(bar);
  /**
   * The words shown are out of date (never loaded, or the clip changed since): they are loaded again once the tab is
   * shown and the card takes edits (an agent round still runs while its new clips arrive), and are not clickable
   * until then, so a word edit never targets a word the clip no longer shows.
   */
  let stale = true;
  let loading = false;
  let loads = 0;
  /** The word whose box is open (its first transcript start), kept across reloads while the word is still shown. */
  let selected: number | null = null;
  /** False with a separate mic track: every word is the streamer's, the voice cannot be switched. */
  let voices = true;

  const showQueue = () => {
    const was = pane.classList.contains("queued");
    pane.classList.toggle("queued", queue.length > 0);
    bar.hidden = queue.length === 0;
    applyQueue.textContent = t("applySubs", { n: queue.length });
    for (const word of words.querySelectorAll<HTMLButtonElement>(".word")) {
      const mine = queue.filter((e) => Math.abs(e.at - Number(word.dataset.at)) < 0.001);
      word.classList.toggle("queued", mine.length > 0);
      const fixes = mine.filter((e) => e.action === "fix");
      const fix = fixes[fixes.length - 1];
      if (fix?.text) word.textContent = fix.text;
    }
    if (was !== (queue.length > 0)) pane.dispatchEvent(new Event(QUEUED, { bubbles: true }));
  };
  const clearQueue = () => {
    queue = [];
    // The words are drawn again from the clip as it is.
    stale = true;
    loads++;
    loading = false;
    showQueue();
    sync();
    loadIfDue();
  };
  const sync = () => {
    for (const control of pane.querySelectorAll<HTMLButtonElement | HTMLInputElement>("button, input"))
      control.disabled = locked(pane);
    for (const word of words.querySelectorAll<HTMLButtonElement>(".word")) word.disabled ||= stale || loading;
    const input = box.querySelector("input");
    for (const b of box.querySelectorAll<HTMLButtonElement>("button[data-text]"))
      b.disabled ||= !input?.value.trim();
  };
  const close = () => {
    selected = null;
    box.hidden = true;
    box.replaceChildren();
    for (const w of words.querySelectorAll(".selected")) w.classList.remove("selected");
  };
  const open = (cue: Cue, word: HTMLButtonElement, typed = "") => {
    for (const w of words.querySelectorAll(".selected")) w.classList.remove("selected");
    word.classList.add("selected");
    selected = cue.ats[0];
    note.hidden = true;
    const input = el("input");
    input.placeholder = cue.text.trim();
    input.value = typed;
    input.addEventListener("input", sync);
    const actions = wordActions(cue, voices).map(({ action, label, text }) => {
      const b = button(t(label), () => {
        const typed = input.value.trim();
        // Queued, nothing renders yet: the box has done its job.
        queue = [...queue, { op: "word", at: cue.ats[0], action, ...(text ? { text: typed } : {}) }];
        close();
        showQueue();
        sync();
      });
      b.dataset.action = action;
      if (text) b.dataset.text = "";
      return b;
    });
    box.replaceChildren(...(cue.state === "dropped" ? [] : [input]), ...actions);
    box.hidden = false;
    sync();
    input.focus();
  };
  const load = () => {
    stale = false;
    loading = true;
    const load = ++loads;
    sync();
    api.clipWords(clip.id).then(
      ({ cues, voices: canSwitch }) => {
        if (load !== loads) return;
        voices = canSwitch !== false;
        loading = false;
        failed.hidden = true;
        const typed = box.querySelector("input")?.value ?? "";
        const keep = selected;
        close();
        words.replaceChildren(
          ...cues.map((cue) => {
            const word = button(cue.text.trim() || cue.whisper.trim(), () => open(cue, word));
            word.dataset.at = String(cue.ats[0]);
            word.className = `word ${cue.state}${cue.streamer ? " streamer" : ""}${cue.voice === "content" ? " content-voice" : ""}`;
            if (cue.whisper.trim() !== cue.text.trim()) word.title = cue.whisper.trim();
            return word;
          }),
        );
        showQueue();
        // The open box stays on its word, with what was typed; a word the clip no longer shows closes it.
        if (keep !== null) {
          const index = cues.findIndex((c) => Math.abs(c.ats[0] - keep) < 0.001);
          if (index >= 0) open(cues[index], words.children[index] as HTMLButtonElement, typed);
          else {
            note.textContent = t("wordGone");
            note.hidden = false;
          }
        }
        sync();
      },
      (e: unknown) => {
        if (load !== loads) return;
        loading = false;
        stale = true;
        failed.textContent = errorMessage(e);
        failed.hidden = false;
        sync();
      },
    );
  };
  const loadIfDue = () => {
    if (stale && !loading && !pane.hidden && !locked(pane)) load();
  };
  pane.addEventListener(SHOWN, loadIfDue);
  pane.addEventListener(REFRESH, (e) => {
    if ((e as CustomEvent<{ clip: boolean }>).detail?.clip) {
      queue = []; // written for the clip as it was
      showQueue();
      stale = true;
      loads++; // an answer for the clip as it was is no longer wanted
      loading = false;
    }
    sync();
    loadIfDue();
  });
  return pane;
}

const TEXT_FIELDS = [
  { field: "hook", label: "hookLabel", value: (c: Clip) => c.hook },
  { field: "post_title", label: "titleLabel", value: (c: Clip) => c.title },
  { field: "post_description", label: "descriptionLabel", value: (c: Clip) => c.description },
] as const;

export function textTab(clip: Clip, apply: Apply): HTMLElement {
  const pane = el("div", "pane text");
  const rows = TEXT_FIELDS.map(({ field, label, value }) => {
    const input = field === "post_description" ? el("textarea") : el("input");
    if (input instanceof HTMLTextAreaElement) input.rows = 3;
    input.name = field;
    input.value = value(clip);
    /** The clip's value the field was last filled with: a field being edited keeps what is typed. */
    let known = input.value;
    const go = button(t("apply"), () => void apply({ op: "text", field, text: input.value.trim() }));
    const sync = () => {
      input.disabled = locked(pane);
      const typed = input.value.trim();
      go.disabled = locked(pane) || typed === value(clip) || (field === "post_title" && !typed);
    };
    input.addEventListener("input", sync);
    const name = el("label", "label", t(label));
    input.id = `${field}-${clip.id}`;
    name.htmlFor = input.id;
    const row = el("div", "row");
    row.append(name, input, go);
    pane.append(row);
    return () => {
      if (input.value === known) input.value = value(clip);
      known = value(clip);
      sync();
    };
  });
  pane.addEventListener(REFRESH, () => rows.forEach((refresh) => refresh()));
  rows.forEach((refresh) => refresh());
  return pane;
}
