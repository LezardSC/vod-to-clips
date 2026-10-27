// @vitest-environment happy-dom
import { describe, expect, it, vi } from "vitest";
import { quotaLine } from "./setup";
import { showProgress } from "./progress";

vi.mock("../api", () => ({ api: { cancelJob: vi.fn() }, on: vi.fn() }));

describe("quota and idle progress", () => {
  it("quota_line_shows_fractions_as_percent", () => {
    expect(quotaLine({ five_hour: 0.36, seven_day: 0.1 })).toContain("36 %");
    expect(quotaLine({ five_hour: 0.36, seven_day: 0.1 })).toContain("10 %");
  });

  it("idle_progress_offers_reply_and_back", () => {
    const root = document.createElement("div");
    const view = showProgress(root);
    const send = vi.fn();
    const back = vi.fn();
    view.rest({ send, back });
    root.querySelector<HTMLButtonElement>("#back")!.click();
    expect(back).toHaveBeenCalled();
    const input = root.querySelector<HTMLInputElement>("form input")!;
    input.value = "oui, refais";
    root.querySelector("form")!.dispatchEvent(new Event("submit", { cancelable: true }));
    expect(send).toHaveBeenCalledWith("oui, refais");
  });
});

describe("setup labels", () => {
  it("step_names_are_readable", async () => {
    const { stepLabel } = await import("./setup");
    expect(stepLabel("DownloadFfmpeg")).toContain("ffmpeg");
    expect(stepLabel("SyncPython")).not.toContain("Sync");
  });
});
