import { describe, expect, it } from "vitest";
import defaults from "../../tests/fixtures/prefs_defaults.json";
import fontKeys from "../../tests/fixtures/sub_fonts.json";
import { DEFAULTS, FONTS, SAFE_BOTTOM_Y, SAFE_TOP_Y, fitScale, parsePrefs, subLine } from "./prefs";

describe("preferences model", () => {
  it("has the same defaults as the factory", () => {
    expect(DEFAULTS).toEqual(defaults);
  });

  it("lists the factory's fonts", () => {
    expect(FONTS.map((f) => f.key).sort()).toEqual(fontKeys);
  });

  it("keeps valid fields and defaults the rest", () => {
    const p = parsePrefs(
      JSON.stringify({ subtitles: { size: 999, font: "anton", words: 4 }, layout: "x", editing: { cuts: false } }),
    );
    expect(p.subtitles.size).toBe(100);
    expect(p.subtitles.words).toBe(4);
    expect(p.layout).toEqual(DEFAULTS.layout);
    expect(p.editing.cuts).toBe(false);
    expect(p.editing.zooms).toBe(true);
  });

  it("falls back to the defaults on nothing or garbage", () => {
    expect(parsePrefs(null)).toEqual(DEFAULTS);
    expect(parsePrefs("{not json")).toEqual(DEFAULTS);
    expect(parsePrefs(JSON.stringify({ subtitles: { font: "comic", text_color: "red" } }))).toEqual(DEFAULTS);
  });

  it("does not share objects with the defaults", () => {
    const p = parsePrefs(null);
    p.subtitles.size = 140;
    expect(DEFAULTS.subtitles.size).toBe(100);
  });

  it("clamps the subtitle line like the factory", () => {
    const at = (s: Partial<typeof DEFAULTS.subtitles>) => subLine({ ...DEFAULTS.subtitles, ...s });
    expect(at({}).y).toBe(820);
    expect(at({ y: 100, size: 140 }).y).toBe(SAFE_TOP_Y + 168);
    expect(at({ y: 1900 }).y).toBe(SAFE_BOTTOM_Y - 10);
    expect(at({}).cssPx).toBeCloseTo(104 / 1.7334, 1);
  });
});

describe("fitScale", () => {
  it("leaves a line that fits", () => {
    expect(fitScale(800, 820)).toBe(1);
  });
  it("shrinks a line wider than the screen band like the render", () => {
    // half = 500 - 40 = 460 -> 920 px wide at most; (1000 + 12) px -> 920 / 1012 = 0.90
    expect(fitScale(1000, 820)).toBe(0.9);
  });
  it("keeps a line below the buttons' top left of them", () => {
    // half = 940 - 500 = 440 -> 880 px; (900 + 12) px -> 0.96
    expect(fitScale(900, 1000)).toBe(0.96);
    expect(fitScale(900, 820)).toBe(1);
  });
});
