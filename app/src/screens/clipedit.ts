import { api, type Clip, type ClipEdit, type Cue, type WordAction } from "../api";
import { type Key, t } from "../i18n";
import { el } from "./dom";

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

export const seconds = (s: number) => `${s.toFixed(1)} s`;

const locked = (node: Element) => node.closest(".locked") !== null;

function button(label: string, onClick: () => void): HTMLButtonElement {
  const b = el("button", undefined, label);
  b.type = "button";
  b.onclick = onClick;
  return b;
}

export function trimTab(clip: Clip, apply: Apply): HTMLElement {
  const pane = el("div", "pane trim");
  const pending = { start: 0, end: 0 };
  let timer: ReturnType<typeof setTimeout> | undefined;
  let waiting = false;
  const length = el("p", "length");
  const buttons: HTMLButtonElement[] = [];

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
    const deltas = { ...pending };
    pending.start = pending.end = 0;
    preview();
    for (const edge of ["start", "end"] as const) {
      const delta = Math.round(deltas[edge] * 100) / 100;
      if (delta && !(await apply({ op: "trim", edge, delta }))) break;
    }
  };
  for (const edge of ["start", "end"] as const) {
    const row = el("div", "row");
    row.append(el("span", "label", t(edge === "start" ? "trimStart" : "trimEnd")));
    for (const step of TRIM_STEPS) {
      const b = button(`${step > 0 ? "+" : "−"}${Math.abs(step)}`, () => {
        pending[edge] += step;
        clearTimeout(timer);
        timer = setTimeout(() => void flush(), TRIM_DEBOUNCE_MS);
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
function wordActions(cue: Cue): { action: WordAction; label: Key; text?: boolean }[] {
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
  /** The words are loaded when the tab is first shown, and again when shown after each render. */
  let stale = true;
  let loads = 0;

  const sync = () => {
    for (const control of pane.querySelectorAll<HTMLButtonElement | HTMLInputElement>("button, input"))
      control.disabled = locked(pane);
    const input = box.querySelector("input");
    for (const b of box.querySelectorAll<HTMLButtonElement>("button[data-text]"))
      b.disabled ||= !input?.value.trim();
  };
  const open = (cue: Cue, word: HTMLButtonElement) => {
    for (const w of words.querySelectorAll(".selected")) w.classList.remove("selected");
    word.classList.add("selected");
    const input = el("input");
    input.placeholder = cue.text.trim();
    input.addEventListener("input", sync);
    const actions = wordActions(cue).map(({ action, label, text }) => {
      const b = button(t(label), () => {
        const typed = input.value.trim();
        void apply({ op: "word", at: cue.ats[0], action, ...(text ? { text: typed } : {}) });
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
    const load = ++loads;
    api.clipWords(clip.id).then(
      ({ cues }) => {
        if (load !== loads) return;
        failed.hidden = true;
        box.hidden = true;
        box.replaceChildren();
        words.replaceChildren(
          ...cues.map((cue) => {
            const word = button(cue.text.trim() || cue.whisper.trim(), () => open(cue, word));
            word.className = `word ${cue.state}${cue.streamer ? " streamer" : ""}`;
            if (cue.whisper.trim() !== cue.text.trim()) word.title = cue.whisper.trim();
            return word;
          }),
        );
        sync();
      },
      (e: unknown) => {
        if (load !== loads) return;
        stale = true;
        failed.textContent = e instanceof Error ? e.message : String(e);
        failed.hidden = false;
      },
    );
  };
  pane.addEventListener(SHOWN, () => {
    if (stale) load();
  });
  pane.addEventListener(REFRESH, (e) => {
    if ((e as CustomEvent<{ clip: boolean }>).detail?.clip) {
      stale = true;
      if (!pane.hidden) load();
    }
    sync();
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
