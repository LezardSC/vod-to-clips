// @vitest-environment happy-dom
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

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

  it("saves_the_startup_language", () => {
    // main.ts must hand startupLang's decision to Rust, or a first launch on French Windows
    // shows a French UI while the skill and Python run in English.
    expect(main).toMatch(/startupLang\(/);
    expect(main).toMatch(/if \(startup\.save\) void api\.setLang\(startup\.lang\)/);
  });
});
