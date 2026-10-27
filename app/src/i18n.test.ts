// @vitest-environment happy-dom
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { detectLang, dictionaries, getLang, setLang, startupLang, t } from "./i18n";

describe("i18n", () => {
  beforeEach(() => setLang("fr"));

  it("t_returns_french_by_default_for_fr_os", () => {
    expect(detectLang("fr-FR")).toBe("fr");
    expect(detectLang("fr")).toBe("fr");
    expect(t("cancel")).toBe("Annuler");
  });

  it("default_language_is_english", async () => {
    vi.resetModules();
    const fresh = await import("./i18n");
    expect(fresh.getLang()).toBe("en");
    expect(fresh.t("cancel")).toBe("Cancel");
  });

  it("first_launch_language_is_saved_to_rust", () => {
    // Nothing saved yet: the OS language is used and must be saved, so Rust, the skill and Python follow it.
    expect(startupLang(null, "fr-FR")).toEqual({ lang: "fr", save: true });
    expect(startupLang(null, "en-US")).toEqual({ lang: "en", save: true });
    expect(startupLang("de", "fr-FR")).toEqual({ lang: "fr", save: true });
    // A saved choice wins and is not saved again.
    expect(startupLang("en", "fr-FR")).toEqual({ lang: "en", save: false });
    expect(startupLang("fr", "en-US")).toEqual({ lang: "fr", save: false });
  });

  it("t_falls_back_to_english_for_other_os_languages", () => {
    expect(detectLang("de-DE")).toBe("en");
    expect(detectLang("en-US")).toBe("en");
    expect(detectLang(undefined)).toBe("en");
  });

  it("every_key_exists_in_both_dictionaries", () => {
    expect(Object.keys(dictionaries.en).sort()).toEqual(Object.keys(dictionaries.fr).sort());
    for (const lang of ["fr", "en"] as const)
      for (const [key, text] of Object.entries(dictionaries[lang])) expect(text, `${lang}.${key}`).not.toBe("");
  });

  it("t_fills_variables", () => {
    setLang("en");
    expect(t("quota", { five: 36, seven: 10 })).toContain("36 %");
  });

  it("set_lang_updates_the_screen_text", () => {
    setLang("en");
    expect(getLang()).toBe("en");
    expect(t("cancel")).toBe("Cancel");
    setLang("fr");
    expect(t("cancel")).toBe("Annuler");
  });

  it("no_screen_hardcodes_accented_text", () => {
    const dir = join(__dirname);
    const files = [
      ...readdirSync(dir).filter((f) => f.endsWith(".ts") && !f.includes("test") && f !== "i18n.ts"),
      ...["screens", "demo"].flatMap((sub) =>
        readdirSync(join(dir, sub))
          .filter((f) => f.endsWith(".ts") && !f.includes("test"))
          .map((f) => join(sub, f)),
      ),
    ];
    for (const file of files) {
      const source = readFileSync(join(dir, file), "utf8").replace(/\/\/.*$/gm, "");
      expect(source, file).not.toMatch(/[éèàçêôùûîÉ«»€]/);
    }
  });
});

describe("language note", () => {
  it("language_note_exists_in_both_languages", () => {
    expect(dictionaries.fr.languageNote).toBeTruthy();
    expect(dictionaries.en.languageNote).toContain("transcribed");
  });
});
