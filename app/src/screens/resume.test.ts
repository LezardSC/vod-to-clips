// @vitest-environment happy-dom
import { describe, expect, it, vi } from "vitest";
import { showResume } from "./resume";

describe("resume screen", () => {
  it("resume_hides_clips_choice_without_clips", () => {
    const root = document.createElement("div");
    const pick = vi.fn();
    showResume(root, { moments: 3, clips: 0 }, pick);
    const buttons = root.querySelectorAll("button");
    expect(buttons.length).toBe(2);
    expect(root.textContent).not.toContain("Review the finished clips");
    buttons[0].click();
    expect(pick).toHaveBeenCalledWith("moments");
    buttons[1].click();
    expect(pick).toHaveBeenCalledWith("new");
  });

  it("resume_offers_the_clips_when_there_are_some", () => {
    const root = document.createElement("div");
    const pick = vi.fn();
    showResume(root, { moments: 3, clips: 2 }, pick);
    const buttons = root.querySelectorAll("button");
    expect(buttons.length).toBe(3);
    buttons[0].click();
    expect(pick).toHaveBeenCalledWith("clips");
  });
});
