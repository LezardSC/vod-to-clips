// @vitest-environment happy-dom
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it, vi } from "vitest";

// Plain paths: happy-dom replaces the global URL, which breaks `new URL(..., import.meta.url)`.
// Without the <link>/<script> tags, happy-dom does not try to load them.
const html = readFileSync(join(import.meta.dirname, "../index.html"), "utf8").replace(/<(link|script)\b[^>]*>(<\/script>)?/g, "");
const main = readFileSync(join(import.meta.dirname, "main.ts"), "utf8");

describe("index.html", () => {
  it("has_every_element_main_queries", () => {
    // A missing element makes main.ts throw before setup runs, leaving a blank window.
    const doc = new DOMParser().parseFromString(html, "text/html");
    const ids = [...main.matchAll(/querySelector(?:<\w+>)?\("#([\w-]+)"\)/g)].map((m) => m[1]);
    expect(ids.length).toBeGreaterThan(0);
    for (const id of ids) expect(doc.getElementById(id), `#${id}`).not.toBeNull();
  });

  it("offers_english_then_french", () => {
    const doc = new DOMParser().parseFromString(html, "text/html");
    const values = [...doc.querySelectorAll<HTMLOptionElement>("#lang option")].map((o) => o.value);
    expect(values).toEqual(["en", "fr"]);
    expect(doc.documentElement.lang).toBe("en");
  });

  it("shows_the_logo_beside_the_title", () => {
    const raw = readFileSync(join(import.meta.dirname, "../index.html"), "utf8");
    expect(raw).toMatch(/<link rel="icon" type="image\/png" href="\/logo\.png" \/>/);
    const doc = new DOMParser().parseFromString(html, "text/html");
    const logo = doc.querySelector<HTMLImageElement>("header img.logo");
    expect(logo?.getAttribute("src")).toBe("/logo.png");
    expect(logo?.getAttribute("alt")).toBe("");
    // main.ts sets #title's textContent on start: an image inside it would vanish.
    expect(doc.querySelector("#title img")).toBeNull();
  });

  it("saves_the_startup_language", () => {
    // main.ts must hand startupLang's decision to Rust, or a first launch on French Windows
    // shows a French UI while the skill and Python run in English.
    expect(main).toMatch(/startupLang\(/);
    expect(main).toMatch(/if \(startup\.save\) void api\.setLang\(startup\.lang\)/);
  });
});

describe("review wiring", () => {
  type Handler = (payload: unknown) => void;

  async function boot() {
    vi.resetModules();
    const handlers = new Map<string, Handler>();
    vi.doMock("@tauri-apps/api/core", () => ({ convertFileSrc: (p: string) => `asset://${p}`, invoke: vi.fn() }));
    vi.doMock("./api", () => ({
      DEMO: false,
      api: {
        getLang: async () => "en",
        setLang: async () => {},
        sendMessage: async () => {},
        resumeJob: async () => {},
        cancelJob: async () => {},
        openOutput: async () => {},
        finishReview: async () => {},
      },
      on: async (event: string, handler: Handler) => void handlers.set(event, handler),
    }));
    vi.doMock("./screens/setup", () => ({ claudeReady: async () => {}, quotaLine: () => "", runSetup: async () => {} }));
    vi.doMock("./screens/vod", () => ({ showVod: () => {} }));
    document.body.innerHTML = new DOMParser().parseFromString(html, "text/html").body.innerHTML;
    await import("./main");
    window.dispatchEvent(new Event("DOMContentLoaded"));
    await vi.waitFor(() => expect(handlers.has("done")).toBe(true));
    await new Promise((r) => setTimeout(r, 0));
    return handlers;
  }

  const clips = [
    { id: 1, file: "C:/clips/1.mp4", title: "one", description: "", hook: "", duration: 30, undo: 0 },
    { id: 2, file: "C:/clips/2.mp4", title: "two", description: "", hook: "", duration: 40, undo: 0 },
  ];

  it("reviewing_phase_shows_review_screen", async () => {
    const handlers = await boot();
    handlers.get("phase")!({ phase: { kind: "Choosing" }, busy: false });
    handlers.get("resume")!({ moments: 3, clips: 2 });
    expect(document.querySelectorAll("#screen button").length).toBe(3);
    handlers.get("clips")!({ moments: 3, clips });
    handlers.get("phase")!({ phase: { kind: "Reviewing" }, busy: false });
    expect(document.querySelectorAll("#screen video").length).toBe(2);
    // A review round keeps the review screen.
    handlers.get("phase")!({ phase: { kind: "Editing" }, busy: true });
    expect(document.querySelectorAll("#screen video").length).toBe(2);
  });

  it("starting_over_shows_moment_choice_as_current_step", async () => {
    const handlers = await boot();
    handlers.get("phase")!({ phase: { kind: "Preparing" }, busy: true });
    handlers.get("phase")!({ phase: { kind: "Choosing" }, busy: false });
    handlers.get("resume")!({ moments: 3, clips: 0 });
    // "Start over": the backend goes straight to Selecting, the progress screen is drawn again.
    handlers.get("phase")!({ phase: { kind: "Selecting" }, busy: true });
    const steps = [...document.querySelectorAll<HTMLElement>("#screen .steps li")];
    expect(steps.find((li) => li.dataset.step === "Prepare")!.className).toBe("past");
    expect(steps.find((li) => li.dataset.step === "Select")!.className).toBe("current waiting");
  });

  it("finished_shows_done_with_clip_files", async () => {
    const handlers = await boot();
    handlers.get("clips")!({ moments: 3, clips });
    handlers.get("phase")!({ phase: { kind: "Reviewing" }, busy: false });
    document.querySelector<HTMLButtonElement>("#finish")!.click();
    const screen = document.querySelector("#screen")!;
    await vi.waitFor(() => expect(screen.querySelector("h2")!.textContent).toBe("Your clips are ready."));
    expect([...screen.querySelectorAll("li")].map((li) => li.textContent)).toEqual(clips.map((c) => c.file));
  });
});
