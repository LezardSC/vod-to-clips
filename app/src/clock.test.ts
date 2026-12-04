import { describe, expect, it } from "vitest";
import { formatClock, parseClock, rangeProblem } from "./clock";

describe("clock", () => {
  it("parses_hours_minutes_and_seconds", () => {
    expect(parseClock("1:02:03")).toBe(3723);
    expect(parseClock("62:03")).toBe(3723);
    expect(parseClock("45")).toBe(45);
    expect(parseClock(" 0:00:10 ")).toBe(10);
  });

  it("refuses_what_is_not_a_time", () => {
    expect(parseClock("1:60:00")).toBeNull();
    expect(parseClock("1:2:3:4")).toBeNull();
    expect(parseClock("abc")).toBeNull();
    expect(parseClock("1h30")).toBeNull();
  });

  it("formats_as_h_mm_ss", () => {
    expect(formatClock(3723)).toBe("1:02:03");
    expect(formatClock(20530.4)).toBe("5:42:10");
  });

  it("names_the_range_problem", () => {
    expect(rangeProblem("2:00:00", "1:00:00", null)).toBe("rangeOrder");
    expect(rangeProblem("1:00:00", "1:00:00", null)).toBe("rangeOrder");
    expect(rangeProblem("", "6:00:00", 3600)).toBe("rangeBeyond");
    expect(rangeProblem("1:00:00", "", 3600)).toBe("rangeBeyond");
    expect(rangeProblem("x", "", null)).toBe("rangeBadTime");
    expect(rangeProblem("", "", 3600)).toBeNull();
    expect(rangeProblem("30:00", "", 3600)).toBeNull();
  });
});
