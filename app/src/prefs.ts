/** The streamer's preferences, as the Preferences screen edits them and `factory/prefs.py` reads them.
 * The factory owns their meaning; this file mirrors its defaults, limits and subtitle placement for the
 * screen and its preview (tests check both sides against tests/fixtures/). */
import antonUrl from "../../factory/fonts/Anton-Regular.ttf?url";
import bangersUrl from "../../factory/fonts/Bangers-Regular.ttf?url";
import bebasUrl from "../../factory/fonts/BebasNeue-Regular.ttf?url";
import luckiestUrl from "../../factory/fonts/LuckiestGuy-Regular.ttf?url";
import montserratUrl from "../../factory/fonts/Montserrat-Black.ttf?url";
import poppinsUrl from "../../factory/fonts/Poppins-ExtraBold.ttf?url";

export type SubtitlePrefs = {
  font: string;
  size: number;
  y: number;
  mode: "one" | "group";
  words: number;
  highlight: boolean;
  text_color: string;
  highlight_color: string;
  content_color: string;
};
export type LayoutPrefs = { cam_side: "top" | "bottom"; cam_height: number | null };
export type EditingPrefs = {
  zooms: boolean;
  zoom_strength: "normal" | "tight";
  zoom_count: "few" | "normal" | "lots";
  cuts: boolean;
  dead_time: number;
  popups: boolean;
  hook: boolean;
};
export type Prefs = { subtitles: SubtitlePrefs; layout: LayoutPrefs; editing: EditingPrefs };

export const DEFAULTS: Prefs = {
  subtitles: {
    font: "anton",
    size: 100,
    y: 820,
    mode: "group",
    words: 3,
    highlight: true,
    text_color: "#FFFFFF",
    highlight_color: "#FFE000",
    content_color: "#7FD4FF",
  },
  layout: { cam_side: "top", cam_height: null },
  editing: {
    zooms: true,
    zoom_strength: "normal",
    zoom_count: "normal",
    cuts: true,
    dead_time: 3.0,
    popups: true,
    hook: true,
  },
};

export const LIMITS = {
  size: { min: 70, max: 140, step: 5 },
  words: { min: 2, max: 4 },
  camHeight: { min: 25, max: 45 },
  deadTime: { min: 1.5, max: 6, step: 0.5 },
};

/** `assSize`: the size the factory gives libass at 100 %; `lineEm`: libass's line height in em (OS/2 win
 * ascent + descent), to turn that size into a CSS font size. */
export const FONTS: {
  key: string;
  family: string;
  label: string;
  url: string;
  assSize: number;
  lineEm: number;
  maxChars: number;
}[] = [
  { key: "anton", family: "Anton", label: "Anton", url: antonUrl, assSize: 104, lineEm: 1.7334, maxChars: 22 },
  { key: "bebas", family: "Bebas Neue", label: "Bebas Neue", url: bebasUrl, assSize: 98, lineEm: 1.3, maxChars: 21 },
  { key: "montserrat", family: "Montserrat Black", label: "Montserrat", url: montserratUrl, assSize: 114, lineEm: 1.562, maxChars: 11 },
  { key: "poppins", family: "Poppins ExtraBold", label: "Poppins", url: poppinsUrl, assSize: 128, lineEm: 1.762, maxChars: 12 },
  { key: "bangers", family: "Bangers", label: "Bangers", url: bangersUrl, assSize: 123, lineEm: 1.757, maxChars: 21 },
  { key: "luckiest", family: "Luckiest Guy", label: "Luckiest Guy", url: luckiestUrl, assSize: 88, lineEm: 1.2256, maxChars: 14 },
];

// TikTok's UI zones (factory/config.py), in output pixels (1080x1920).
export const OUT_W = 1080;
export const OUT_H = 1920;
export const SAFE_TOP_Y = 160;
export const SAFE_BOTTOM_Y = 1480;
export const SUB_X = 500;
export const SUB_OUTLINE = 6;
const SAFE_LEFT_X = 40;
const SAFE_RIGHT_X = 940;
const SAFE_RIGHT_Y = 820;

const HEX = /^#[0-9A-F]{6}$/;
const isInt = (v: unknown, min: number, max: number) => Number.isInteger(v) && (v as number) >= min && (v as number) <= max;

const CHECKS: { [S in keyof Prefs]: { [K in keyof Prefs[S]]: (v: unknown) => boolean } } = {
  subtitles: {
    font: (v) => FONTS.some((f) => f.key === v),
    size: (v) => isInt(v, LIMITS.size.min, LIMITS.size.max),
    y: (v) => Number.isInteger(v),
    mode: (v) => v === "one" || v === "group",
    words: (v) => isInt(v, LIMITS.words.min, LIMITS.words.max),
    highlight: (v) => typeof v === "boolean",
    text_color: (v) => typeof v === "string" && HEX.test(v),
    highlight_color: (v) => typeof v === "string" && HEX.test(v),
    content_color: (v) => typeof v === "string" && HEX.test(v),
  },
  layout: {
    cam_side: (v) => v === "top" || v === "bottom",
    cam_height: (v) => v === null || isInt(v, LIMITS.camHeight.min, LIMITS.camHeight.max),
  },
  editing: {
    zooms: (v) => typeof v === "boolean",
    zoom_strength: (v) => v === "normal" || v === "tight",
    zoom_count: (v) => v === "few" || v === "normal" || v === "lots",
    cuts: (v) => typeof v === "boolean",
    dead_time: (v) => typeof v === "number" && v >= LIMITS.deadTime.min && v <= LIMITS.deadTime.max,
    popups: (v) => typeof v === "boolean",
    hook: (v) => typeof v === "boolean",
  },
};

export const copyPrefs = (p: Prefs): Prefs => JSON.parse(JSON.stringify(p));

/** The saved JSON over the defaults, field by field: anything missing or invalid keeps its default. */
export function parsePrefs(json: string | null): Prefs {
  const out = copyPrefs(DEFAULTS);
  let data: unknown = null;
  try {
    data = json ? JSON.parse(json) : null;
  } catch {
    return out;
  }
  if (!data || typeof data !== "object") return out;
  for (const section of Object.keys(CHECKS) as (keyof Prefs)[]) {
    const given = (data as Record<string, unknown>)[section];
    if (!given || typeof given !== "object") continue;
    const target = out[section] as Record<string, unknown>;
    const checks = CHECKS[section] as Record<string, (v: unknown) => boolean>;
    for (const [key, ok] of Object.entries(checks)) {
      const v = (given as Record<string, unknown>)[key];
      if (v !== undefined && ok(v)) target[key] = v;
    }
  }
  return out;
}

/** Rows reserved above the line (factory.prefs.sub_metrics): 120 px at 100 %, or the font's own line height
 * (its libass size) when that is taller. */
function bandHeight(s: SubtitlePrefs): number {
  const font = FONTS.find((f) => f.key === s.font) ?? FONTS[0];
  return Math.round((Math.max(120, font.assSize) * s.size) / 100);
}

/** Where the factory puts the subtitle line (factory.prefs.sub_metrics): its bottom `y` and its CSS size,
 * both in output pixels. */
export function subLine(s: SubtitlePrefs): { cssPx: number; y: number } {
  const font = FONTS.find((f) => f.key === s.font) ?? FONTS[0];
  const lineH = bandHeight(s);
  const y = Math.min(Math.max(s.y, SAFE_TOP_Y + lineH), SAFE_BOTTOM_Y - 10);
  return { cssPx: Math.round((font.assSize * s.size) / 100) / font.lineEm, y };
}

/** The factory shrinks a line too wide for the screen, or below the top of TikTok's buttons too wide to stay
 * left of them (factory.subtitles._fit_tag): the scale (1 = unchanged) for a line `textWidth` wide (output
 * pixels, outline excluded) whose bottom is at `y`. */
export function fitScale(textWidth: number, y: number): number {
  let half = SUB_X - SAFE_LEFT_X;
  if (y > SAFE_RIGHT_Y) half = Math.min(half, SAFE_RIGHT_X - SUB_X);
  const width = textWidth + 2 * SUB_OUTLINE;
  return width <= 2 * half ? 1 : Math.floor((2 * half * 100) / width) / 100;
}

/** How the factory cuts the words into lines (factory.prefs.sub_metrics): at most `maxWords` words and
 * `maxChars` characters (spaces included) per line. */
export function lineLimits(s: SubtitlePrefs): { maxWords: number; maxChars: number } {
  const font = FONTS.find((f) => f.key === s.font) ?? FONTS[0];
  return { maxWords: s.mode === "one" ? 1 : s.words, maxChars: Math.max(8, Math.floor((font.maxChars * 100) / s.size)) };
}

/** The y range the position slider offers at this size (always inside the safe zone). */
export function yRange(s: SubtitlePrefs): { min: number; max: number } {
  return { min: SAFE_TOP_Y + bandHeight(s), max: SAFE_BOTTOM_Y - 10 };
}
