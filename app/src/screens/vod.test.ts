// @vitest-environment happy-dom
import { describe, expect, it, vi } from "vitest";
import { dictionaries, setLang } from "../i18n";
import { showVod } from "./vod";

vi.mock("../api", () => ({ api: { startJob: vi.fn(), vodDuration: vi.fn() }, on: vi.fn() }));
vi.mock("@tauri-apps/plugin-dialog", () => ({ open: vi.fn() }));

import { open } from "@tauri-apps/plugin-dialog";
import { api } from "../api";

const flush = () => new Promise((r) => setTimeout(r, 0));

/** The VOD screen with `file` picked (the duration call answers `duration`). */
async function picked(file = "C:/v.mp4", duration: number | null = 20530) {
  vi.mocked(open).mockResolvedValue(file);
  vi.mocked(api.vodDuration).mockResolvedValue(duration);
  vi.mocked(api.startJob).mockResolvedValue(undefined);
  const root = document.createElement("div");
  const onError = vi.fn();
  showVod(root, onError);
  root.querySelector<HTMLButtonElement>("#pick")!.click();
  await flush();
  await flush();
  return { root, onError };
}

function type(root: HTMLElement, id: string, value: string) {
  const el = root.querySelector<HTMLInputElement | HTMLTextAreaElement>(`#${id}`)!;
  el.value = value;
  el.dispatchEvent(new Event("input"));
}

describe("vod screen", () => {
  it("explains_that_the_language_is_also_the_streams_language", () => {
    for (const lang of ["fr", "en"] as const) {
      setLang(lang);
      const root = document.createElement("div");
      showVod(root, vi.fn());
      expect(root.querySelector(".note")!.textContent).toBe(dictionaries[lang].languageNote);
    }
  });

  it("start_sends_instructions_and_range", async () => {
    setLang("en");
    const { root } = await picked();
    type(root, "instructions", "  funny moments\nno breaks  ");
    type(root, "from", "3:00:00");
    root.querySelector<HTMLButtonElement>("#start")!.click();
    expect(api.startJob).toHaveBeenLastCalledWith("C:/v.mp4", null, "funny moments\nno breaks", 10800, null);
  });

  it("bad_range_blocks_start_with_a_message", async () => {
    setLang("en");
    const { root } = await picked();
    vi.mocked(api.startJob).mockClear();
    type(root, "from", "7:00:00");
    root.querySelector<HTMLButtonElement>("#start")!.click();
    expect(api.startJob).not.toHaveBeenCalled();
    expect(root.querySelector("#range-error")!.textContent).toBe(dictionaries.en.rangeBeyond);
  });

  it("shows_the_duration_after_picking", async () => {
    setLang("en");
    const { root } = await picked("C:/v.mp4", 20530);
    expect(root.querySelector("#vod-duration")!.textContent).toContain("5:42:10");
  });

  it("an_unknown_duration_does_not_block_start", async () => {
    setLang("en");
    const { root } = await picked("C:/w.mp4", null);
    type(root, "from", "9:00:00");
    root.querySelector<HTMLButtonElement>("#start")!.click();
    expect(api.startJob).toHaveBeenLastCalledWith("C:/w.mp4", null, null, 32400, null);
  });

  it("instructions_are_capped", async () => {
    const { root } = await picked();
    expect(root.querySelector("#instructions")!.getAttribute("maxlength")).toBe("2000");
  });

  it("fields_survive_a_failed_start", async () => {
    setLang("en");
    const { root, onError } = await picked("C:/x.mp4");
    vi.mocked(api.startJob).mockRejectedValueOnce("boom");
    type(root, "instructions", "keep me");
    type(root, "to", "1:00:00");
    root.querySelector<HTMLButtonElement>("#start")!.click();
    await flush();
    expect(onError).toHaveBeenCalled();
    const again = document.createElement("div");
    showVod(again, vi.fn());
    expect(again.querySelector<HTMLTextAreaElement>("#instructions")!.value).toBe("keep me");
    expect(again.querySelector<HTMLInputElement>("#to")!.value).toBe("1:00:00");
  });

  it("picking_another_vod_empties_instructions_and_range", async () => {
    const { root } = await picked("C:/y.mp4");
    type(root, "instructions", "for y");
    type(root, "from", "10:00");
    vi.mocked(open).mockResolvedValue("C:/z.mp4");
    root.querySelector<HTMLButtonElement>("#pick")!.click();
    await flush();
    expect(root.querySelector<HTMLTextAreaElement>("#instructions")!.value).toBe("");
    expect(root.querySelector<HTMLInputElement>("#from")!.value).toBe("");
  });

  it("shows_the_first_run_note", () => {
    for (const lang of ["fr", "en"] as const) {
      setLang(lang);
      const root = document.createElement("div");
      showVod(root, vi.fn());
      expect(root.querySelector("#first-run-note")!.textContent).toBe(dictionaries[lang].firstRunNote);
    }
  });
});
