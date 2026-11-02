// @vitest-environment happy-dom
import { afterEach, describe, expect, it, vi } from "vitest";
import { setLang } from "../i18n";
import { DEFAULTS, copyPrefs, type Prefs } from "../prefs";
import { buildPrefs, renderPreview } from "./prefs";

vi.mock("../api", () => ({ api: { getPrefs: vi.fn(), setPrefs: vi.fn() } }));

function field(root: HTMLElement, name: string): HTMLInputElement | HTMLSelectElement {
  return root.querySelector<HTMLInputElement>(`[data-field="${name}"]`)!;
}

function setField(root: HTMLElement, name: string, value: string) {
  const el = field(root, name);
  el.value = value;
  el.dispatchEvent(new Event("input", { bubbles: true }));
  el.dispatchEvent(new Event("change", { bubbles: true }));
}

function mount(initial: Prefs = DEFAULTS) {
  const root = document.createElement("div");
  document.body.append(root);
  const onSave = vi.fn();
  const onClose = vi.fn();
  const view = buildPrefs(root, copyPrefs(initial), onSave, onClose);
  return { root, onSave, onClose, view };
}

afterEach(() => {
  document.body.innerHTML = "";
  setLang("en");
});

describe("preferences dialog", () => {
  it("saves the edited value", () => {
    const { root, onSave } = mount();
    setField(root, "subtitles.size", "120");
    setField(root, "layout.cam_side", "bottom");
    root.querySelector<HTMLButtonElement>("button.save")!.click();
    const saved: Prefs = onSave.mock.calls[0][0];
    expect(saved.subtitles.size).toBe(120);
    expect(saved.layout.cam_side).toBe("bottom");
    expect(saved.editing).toEqual(DEFAULTS.editing);
  });

  it("resets the form to the defaults without saving", () => {
    const changed = copyPrefs(DEFAULTS);
    changed.subtitles.font = "bebas";
    changed.editing.cuts = false;
    const { root, onSave } = mount(changed);
    root.querySelector<HTMLButtonElement>("button.reset")!.click();
    expect(field(root, "subtitles.font").value).toBe("anton");
    expect((field(root, "editing.cuts") as HTMLInputElement).checked).toBe(true);
    expect(onSave).not.toHaveBeenCalled();
    root.querySelector<HTMLButtonElement>("button.save")!.click();
    expect(onSave.mock.calls[0][0]).toEqual(DEFAULTS);
  });

  it("hides words per group in one-word mode", () => {
    const { root } = mount();
    const row = field(root, "subtitles.words").closest<HTMLElement>(".row")!;
    expect(row.hidden).toBe(false);
    setField(root, "subtitles.mode", "one");
    expect(row.hidden).toBe(true);
  });

  it("keeps cam height on Auto until a value is chosen", () => {
    const { root, onSave } = mount();
    root.querySelector<HTMLButtonElement>("button.save")!.click();
    expect(onSave.mock.calls[0][0].layout.cam_height).toBeNull();
    setField(root, "layout.cam_height", "40");
    root.querySelector<HTMLButtonElement>("button.save")!.click();
    expect(onSave.mock.calls[1][0].layout.cam_height).toBe(40);
  });

  it("cancel closes without saving", () => {
    const { root, onSave, onClose } = mount();
    root.querySelector<HTMLButtonElement>("button.cancel")!.click();
    expect(onClose).toHaveBeenCalled();
    expect(onSave).not.toHaveBeenCalled();
  });

  it("shows the explanations for dead time and chat pop-ups", () => {
    const { root } = mount();
    expect(root.textContent).toContain("Shorter pauses are always kept.");
    expect(root.textContent).toContain("Only works when you give the VOD's Twitch link");
  });

  it("is in French when the language is French", () => {
    setLang("fr");
    const { root } = mount();
    expect(root.textContent).toContain("Sous-titres");
    expect(root.querySelector("button.save")!.textContent).toBe("Enregistrer");
  });
});

describe("preview", () => {
  const preview = (p: Prefs, tick = 0) => {
    const box = document.createElement("div");
    renderPreview(box, p, tick);
    return box;
  };

  it("puts the cam block at the chosen side", () => {
    const p = copyPrefs(DEFAULTS);
    expect(preview(p).querySelector<HTMLElement>(".cam")!.style.top).toBe("0%");
    p.layout.cam_side = "bottom";
    expect(preview(p).querySelector<HTMLElement>(".cam")!.style.bottom).toBe("0%");
  });

  it("draws the subtitle in the chosen font and colors", () => {
    const p = copyPrefs(DEFAULTS);
    p.subtitles.font = "bebas";
    p.subtitles.text_color = "#00FF00";
    const sub = preview(p).querySelector<HTMLElement>(".sub")!;
    expect(sub.style.fontFamily).toContain("Bebas Neue");
    expect(sub.style.color).toMatch(/#00ff00|rgb\(0, 255, 0\)/i);
    expect(sub.querySelector(".hl")).not.toBeNull();
  });

  it("lists each font name in its own face", () => {
    const { root } = mount();
    const sel = field(root, "subtitles.font") as HTMLSelectElement;
    expect(sel.querySelector<HTMLOptionElement>('option[value="bebas"]')!.style.fontFamily).toContain("Bebas Neue");
    expect(sel.style.fontFamily).toContain("Anton");
    setField(root, "subtitles.font", "poppins");
    expect(sel.style.fontFamily).toContain("Poppins");
  });

  it("shows one word at a time in one-word mode", () => {
    const p = copyPrefs(DEFAULTS);
    p.subtitles.mode = "one";
    expect(preview(p, 2).querySelector(".sub")!.textContent!.trim().split(/\s+/)).toHaveLength(1);
  });

  it("has no highlight when highlighting is off", () => {
    const p = copyPrefs(DEFAULTS);
    p.subtitles.highlight = false;
    expect(preview(p).querySelector(".sub .hl")).toBeNull();
  });
});

describe("preview grouping (final review)", () => {
  it("breaks lines at the font's character limit like the factory", () => {
    // English sample: "No way that was actually insane", its last two words the content's voice.
    const p = copyPrefs(DEFAULTS);
    const text = (tick: number) => {
      const box = document.createElement("div");
      renderPreview(box, p, tick);
      return box.querySelector(".sub")!.textContent!.trim();
    };
    expect(text(4)).toBe("actually insane"); // Anton: 22 characters per line
    p.subtitles.font = "montserrat"; // 11 characters per line at 100 %
    expect(text(4)).toBe("actually");
    expect(text(0)).toBe("No way that");
  });
});

describe("preferences dialog fixes", () => {
  it("shows an error and stays open when saving fails", async () => {
    const root = document.createElement("div");
    document.body.append(root);
    const onClose = vi.fn();
    buildPrefs(root, copyPrefs(DEFAULTS), async () => { throw new Error("disk full"); }, onClose);
    root.querySelector<HTMLButtonElement>("button.save")!.click();
    await new Promise((r) => setTimeout(r, 0));
    const err = root.querySelector<HTMLElement>("p.error")!;
    expect(err.hidden).toBe(false);
    expect(err.textContent).toContain("disk full");
    expect(onClose).not.toHaveBeenCalled();
  });

  it("shows an off-grid cam height and dead time", () => {
    const p = copyPrefs(DEFAULTS);
    p.layout.cam_height = 33;
    p.editing.dead_time = 2.2;
    const { root } = mount(p);
    expect(field(root, "layout.cam_height").value).toBe("33");
    expect(field(root, "editing.dead_time").value).toBe("2.2");
  });

  it("centres the preview subtitle at SUB_X", () => {
    const box = document.createElement("div");
    renderPreview(box, copyPrefs(DEFAULTS));
    expect(box.querySelector<HTMLElement>(".sub")!.style.left).toBe(`${500 * (270 / 1080)}px`);
  });
});
