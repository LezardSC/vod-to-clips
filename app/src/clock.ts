/** Times typed on the VOD screen: `H:MM:SS`, `MM:SS` or seconds, in the video file's time. */

/** Seconds, or null when `text` is not a time. */
export function parseClock(text: string): number | null {
  const parts = text.trim().split(":");
  if (parts.length > 3 || parts.some((p) => !/^\d+$/.test(p))) return null;
  const [first, ...rest] = parts.map(Number);
  if (rest.some((n) => n >= 60)) return null;
  return rest.reduce((total, n) => total * 60 + n, first);
}

export function formatClock(seconds: number): string {
  const s = Math.round(seconds);
  const mm = String(Math.floor((s % 3600) / 60)).padStart(2, "0");
  const ss = String(s % 60).padStart(2, "0");
  return `${Math.floor(s / 3600)}:${mm}:${ss}`;
}

export type RangeProblem = "rangeBadTime" | "rangeOrder" | "rangeBeyond";

/** What is wrong with the range typed (an i18n key), or null. Empty = the start / end of the VOD. */
export function rangeProblem(fromText: string, toText: string, duration: number | null): RangeProblem | null {
  const from = fromText.trim() ? parseClock(fromText) : 0;
  const to = toText.trim() ? parseClock(toText) : duration;
  if (from === null || (toText.trim() && to === null)) return "rangeBadTime";
  if (duration !== null && (from >= duration || (to !== null && to > duration))) return "rangeBeyond";
  if (to !== null && from >= to) return "rangeOrder";
  return null;
}
