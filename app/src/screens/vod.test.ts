// @vitest-environment happy-dom
import { describe, expect, it, vi } from "vitest";
import { dictionaries, setLang } from "../i18n";
import { showVod } from "./vod";

vi.mock("../api", () => ({ api: { startJob: vi.fn() }, on: vi.fn() }));
vi.mock("@tauri-apps/plugin-dialog", () => ({ open: vi.fn() }));

describe("vod screen", () => {
  it("explains_that_the_language_is_also_the_streams_language", () => {
    for (const lang of ["fr", "en"] as const) {
      setLang(lang);
      const root = document.createElement("div");
      showVod(root, vi.fn());
      expect(root.querySelector(".note")!.textContent).toBe(dictionaries[lang].languageNote);
    }
  });
});
