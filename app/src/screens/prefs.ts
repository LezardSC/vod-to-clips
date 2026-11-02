/** Preferences: subtitles, layout and editing settings, with a live preview. They are saved for the app and
 * apply to the clips edited from then on (factory/prefs.py takes a copy when a VOD's editing starts). */
import { api } from "../api";
import { type Key, t } from "../i18n";
import {
  DEFAULTS,
  FONTS,
  LIMITS,
  OUT_H,
  OUT_W,
  SUB_X,
  fitScale,
  type Prefs,
  copyPrefs,
  lineLimits,
  parsePrefs,
  subLine,
  yRange,
} from "../prefs";
import { el } from "./dom";

const SWATCHES = ["#FFFFFF", "#FFE000", "#39FF14", "#FF3B6B", "#9146FF", "#7FD4FF"];
const PREVIEW_W = 270;
const SCALE = PREVIEW_W / OUT_W;
const AUTO_CAM = 34; // what the preview draws for an Auto cam height (a typical 16:9 cam band)
const CONTENT_WORDS = 2; // the sample line's last words are the content's voice

type Kind = "int" | "float" | "bool" | "text" | "color" | "camHeight";
type Field = { name: string; kind: Kind; control: HTMLInputElement | HTMLSelectElement };

function get(p: Prefs, name: string): unknown {
  const [section, key] = name.split(".") as [keyof Prefs, string];
  return (p[section] as Record<string, unknown>)[key];
}

function put(p: Prefs, name: string, value: unknown): void {
  const [section, key] = name.split(".") as [keyof Prefs, string];
  (p[section] as Record<string, unknown>)[key] = value;
}

let fontsLoaded = false;
function loadFonts(): void {
  if (fontsLoaded || typeof FontFace === "undefined" || !document.fonts) return;
  fontsLoaded = true;
  for (const f of FONTS) {
    const face = new FontFace(f.family, `url(${f.url})`);
    document.fonts.add(face);
    void face.load().catch(() => {});
  }
}

/** The sample line cut into the lines the factory would show (subtitles._lines: word and character limits,
 * and a line never mixes the two voices). */
function groups(words: string[], maxWords: number, maxChars: number): { word: string; content: boolean; index: number }[][] {
  const out: { word: string; content: boolean; index: number }[][] = [];
  let cur: { word: string; content: boolean; index: number }[] = [];
  words.forEach((word, index) => {
    const content = index >= words.length - CONTENT_WORDS;
    const text = [...cur.map((w) => w.word), word].join(" ");
    if (cur.length && (cur.length >= maxWords || text.length > maxChars || cur[0].content !== content)) {
      out.push(cur);
      cur = [];
    }
    cur.push({ word, content, index });
  });
  if (cur.length) out.push(cur);
  return out;
}

/** Draw the 9:16 preview of `p` into `box`; `tick` picks the word being said. */
export function renderPreview(box: HTMLElement, p: Prefs, tick = 0): void {
  const s = p.subtitles;
  const camPct = p.layout.cam_height ?? AUTO_CAM;
  const cam = el("div", "cam", t("prefsPreviewCam"));
  const content = el("div", "content", t("prefsPreviewContent"));
  cam.style.height = `${camPct}%`;
  content.style.height = `${100 - camPct}%`;
  if (p.layout.cam_side === "bottom") {
    cam.style.bottom = "0%";
    content.style.top = "0%";
  } else {
    cam.style.top = "0%";
    content.style.bottom = "0%";
  }

  const words = t("prefsSample").split(/\s+/);
  const current = tick % words.length;
  const { maxWords, maxChars } = lineLimits(s);
  const line = groups(words, maxWords, maxChars).find((g) => g.some((w) => w.index === current))!;
  const font = FONTS.find((f) => f.key === s.font) ?? FONTS[0];
  const { cssPx, y } = subLine(s);
  const sub = el("div", "sub");
  sub.style.fontFamily = `"${font.family}"`;
  sub.style.fontSize = `${cssPx * SCALE}px`;
  // The render centres the line at SUB_X, not at the middle of the picture.
  sub.style.left = `${SUB_X * SCALE}px`;
  sub.style.right = "auto";
  sub.style.transform = "translateX(-50%)";
  sub.style.bottom = `${((OUT_H - y) / OUT_H) * 100}%`;
  sub.style.color = s.text_color;
  // A line too wide is shown smaller, as in the render (needs a canvas: no shrink where there is none).
  const ctx = document.createElement("canvas").getContext?.("2d") ?? null;
  if (ctx) {
    ctx.font = `${cssPx}px "${font.family}"`;
    const k = fitScale(ctx.measureText(line.map((w) => w.word).join(" ")).width, y);
    if (k < 1) {
      sub.style.transform = `translateX(-50%) scale(${k})`;
      sub.style.transformOrigin = "50% 100%";
    }
  }
  for (const [i, w] of line.entries()) {
    if (i) sub.append(" ");
    const voice = w.content ? s.content_color : s.highlight_color;
    if (s.highlight && w.index === current) {
      const hl = el("span", "hl", w.word);
      hl.style.color = voice;
      sub.append(hl);
    } else if (!s.highlight && w.content) {
      const c = el("span", "voice", w.word);
      c.style.color = s.content_color;
      sub.append(c);
    } else sub.append(w.word);
  }
  box.replaceChildren(cam, content, sub);
}

const fontFace = (key: string) => `"${(FONTS.find((f) => f.key === key) ?? FONTS[0]).family}", sans-serif`;

/** Each font name in its own face (the fonts are loaded for the preview). Where the OS draws the option list
 * natively and ignores this, the list simply stays in the app's font. */
function fontSelect(s: HTMLSelectElement): HTMLSelectElement {
  for (const o of Array.from(s.options)) o.style.fontFamily = fontFace(o.value);
  return s;
}

/** The form, bound to `prefs` (edited in place). Returns a `tick` for the preview's animation. */
export function buildPrefs(
  root: HTMLElement,
  prefs: Prefs,
  onSave: (p: Prefs) => void | Promise<void>,
  onClose: () => void,
): { tick: () => void } {
  loadFonts();
  let state = prefs;
  let frame = 0;
  const fields: Field[] = [];

  const label = (key: Key, control: HTMLElement, hint?: Key) => {
    const row = el("div", "row");
    const l = el("label");
    l.append(el("span", "name", t(key)), control);
    row.append(l);
    if (hint) row.append(el("p", "hint", t(hint)));
    return row;
  };
  const select = (name: string, kind: Kind, options: [string, string][]) => {
    const s = el("select");
    for (const [value, text] of options) {
      const o = el("option", undefined, text);
      o.value = value;
      s.append(o);
    }
    fields.push({ name, kind, control: s });
    s.dataset.field = name;
    return s;
  };
  const range = (name: string, kind: Kind, min: number, max: number, step = 1) => {
    const r = el("input");
    r.type = "range";
    Object.assign(r, { min: String(min), max: String(max), step: String(step) });
    fields.push({ name, kind, control: r });
    r.dataset.field = name;
    return r;
  };
  const check = (name: string) => {
    const c = el("input");
    c.type = "checkbox";
    fields.push({ name, kind: "bool", control: c });
    c.dataset.field = name;
    return c;
  };
  const color = (name: string) => {
    const wrap = el("span", "colors");
    const c = el("input");
    c.type = "color";
    c.dataset.field = name;
    fields.push({ name, kind: "color", control: c });
    for (const hex of SWATCHES) {
      const b = el("button", "swatch");
      b.type = "button";
      b.style.background = hex;
      b.title = hex;
      b.onclick = () => {
        c.value = hex.toLowerCase();
        c.dispatchEvent(new Event("input", { bubbles: true }));
      };
      wrap.append(b);
    }
    wrap.prepend(c);
    return wrap;
  };

  // Subtitles
  const subs = el("section", "tab");
  const yControl = range("subtitles.y", "int", 0, OUT_H, 1) as HTMLInputElement;
  const fontControl = fontSelect(select("subtitles.font", "text", FONTS.map((f) => [f.key, f.label])));
  const wordsRow = label("prefsWords", select("subtitles.words", "int", [["2", "2"], ["3", "3"], ["4", "4"]]));
  subs.append(
    label("prefsFont", fontControl),
    label("prefsSize", range("subtitles.size", "int", LIMITS.size.min, LIMITS.size.max, LIMITS.size.step)),
    label("prefsPosition", yControl, "prefsPositionHint"),
    label("prefsMode", select("subtitles.mode", "text", [["one", t("prefsModeOne")], ["group", t("prefsModeGroup")]])),
    wordsRow,
    label("prefsHighlight", check("subtitles.highlight")),
    label("prefsTextColor", color("subtitles.text_color")),
    label("prefsHighlightColor", color("subtitles.highlight_color")),
    label("prefsContentColor", color("subtitles.content_color"), "prefsContentColorHint"),
  );
  // Layout
  const layout = el("section", "tab");
  const heights: [string, string][] = [["", t("prefsAuto")]];
  for (let h = LIMITS.camHeight.min; h <= LIMITS.camHeight.max; h += 5) heights.push([String(h), `${h} %`]);
  layout.append(
    label("prefsCam", select("layout.cam_side", "text", [["top", t("prefsCamTop")], ["bottom", t("prefsCamBottom")]]), "prefsCamHint"),
    label("prefsCamHeight", select("layout.cam_height", "camHeight", heights)),
  );
  // Editing
  const editing = el("section", "tab");
  const deadTimes: [string, string][] = [];
  for (let s = LIMITS.deadTime.min; s <= LIMITS.deadTime.max; s += LIMITS.deadTime.step)
    deadTimes.push([String(s), t("prefsSeconds", { n: s })]);
  editing.append(
    label("prefsZooms", check("editing.zooms")),
    label("prefsZoomStrength", select("editing.zoom_strength", "text", [["normal", t("prefsZoomNormal")], ["tight", t("prefsZoomTight")]])),
    label("prefsZoomCount", select("editing.zoom_count", "text", [["few", t("prefsFew")], ["normal", t("prefsNormal")], ["lots", t("prefsLots")]])),
    label("prefsCuts", check("editing.cuts")),
    label("prefsDeadTime", select("editing.dead_time", "float", deadTimes), "prefsDeadTimeHint"),
    label("prefsPopups", check("editing.popups"), "prefsPopupsHint"),
    label("prefsHook", check("editing.hook")),
  );

  const tabs = el("nav", "tabs");
  const sections: [Key, HTMLElement][] = [["prefsTabSubtitles", subs], ["prefsTabLayout", layout], ["prefsTabEditing", editing]];
  for (const [key, section] of sections) {
    const b = el("button", undefined, t(key));
    b.type = "button";
    b.onclick = () => {
      for (const [, s] of sections) s.hidden = s !== section;
      for (const x of tabs.children) x.classList.toggle("current", x === b);
    };
    tabs.append(b);
  }
  (tabs.firstElementChild as HTMLElement).classList.add("current");
  layout.hidden = editing.hidden = true;

  const preview = el("div", "preview");
  const cancel = el("button", "cancel", t("cancel"));
  const reset = el("button", "reset", t("prefsReset"));
  const save = el("button", "save", t("prefsSave"));
  for (const b of [cancel, reset, save]) b.type = "button";
  const buttons = el("div", "buttons");
  buttons.append(cancel, reset, save);
  const form = el("div", "form");
  form.append(tabs, subs, layout, editing);
  const body = el("div", "body");
  body.append(form, preview);
  root.replaceChildren(el("h2", undefined, t("prefsTitle")), el("p", "note", t("prefsNote")), body, buttons);

  const show = () => {
    for (const f of fields) {
      const v = get(state, f.name);
      if (f.kind === "bool") (f.control as HTMLInputElement).checked = v as boolean;
      else if (f.kind === "color") f.control.value = String(v).toLowerCase();
      else if (f.kind === "camHeight") f.control.value = v === null ? "" : String(v);
      else f.control.value = String(v);
      // A valid value off the dropdown's grid (a hand-edited file) gets an option of its own.
      if (f.control instanceof HTMLSelectElement && f.control.value !== String(v ?? "")) {
        const o = el("option", undefined, f.kind === "camHeight" ? `${v} %` : f.name === "editing.dead_time" ? t("prefsSeconds", { n: v as number }) : String(v));
        o.value = String(v);
        f.control.append(o);
        f.control.value = String(v);
      }
    }
    refresh();
  };
  const refresh = () => {
    // The slider runs bottom to top like the picture: its value is the line's distance from the bottom.
    const r = yRange(state.subtitles);
    yControl.min = String(OUT_H - r.max);
    yControl.max = String(OUT_H - r.min);
    yControl.value = String(OUT_H - subLine(state.subtitles).y);
    wordsRow.hidden = state.subtitles.mode === "one";
    fontControl.style.fontFamily = fontFace(state.subtitles.font); // the closed select shows the chosen font
    renderPreview(preview, state, frame);
  };
  const read = (f: Field) => {
    const raw = f.control.value;
    const value =
      f.kind === "bool" ? (f.control as HTMLInputElement).checked
      : f.kind === "int" ? Number.parseInt(raw, 10)
      : f.kind === "float" ? Number.parseFloat(raw)
      : f.kind === "color" ? raw.toUpperCase()
      : f.kind === "camHeight" ? (raw === "" ? null : Number.parseInt(raw, 10))
      : raw;
    put(state, f.name, f.name === "subtitles.y" ? OUT_H - (value as number) : value);
    if (f.name === "subtitles.size") put(state, "subtitles.y", subLine(state.subtitles).y);
    refresh();
  };
  for (const f of fields) {
    f.control.addEventListener("input", () => read(f));
    f.control.addEventListener("change", () => read(f));
  }
  cancel.onclick = onClose;
  reset.onclick = () => {
    state = copyPrefs(DEFAULTS);
    show();
  };
  const problem = el("p", "error");
  problem.hidden = true;
  buttons.before(problem);
  save.onclick = async () => {
    problem.hidden = true;
    try {
      await onSave(copyPrefs(state));
    } catch (e) {
      problem.textContent = t("prefsSaveFailed", { error: String(e) });
      problem.hidden = false;
    }
  };
  show();
  return {
    tick: () => {
      frame += 1;
      renderPreview(preview, state, frame);
    },
  };
}

/** Open the Preferences dialog over the current screen; resolves when it closes. */
export async function openPrefs(): Promise<void> {
  const saved = await api.getPrefs().catch(() => null);
  const dialog = el("dialog", "prefs");
  document.body.append(dialog);
  return new Promise((resolve) => {
    let timer = 0;
    const close = () => {
      window.clearInterval(timer);
      dialog.close?.();
      dialog.remove();
      resolve();
    };
    const view = buildPrefs(
      dialog,
      parsePrefs(saved),
      async (p) => {
        await api.setPrefs(JSON.stringify(p));
        close();
      },
      close,
    );
    dialog.addEventListener("cancel", close); // Escape
    timer = window.setInterval(view.tick, 450);
    if (dialog.showModal) dialog.showModal();
    else dialog.setAttribute("open", "");
  });
}
