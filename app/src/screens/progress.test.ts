// @vitest-environment happy-dom
import { describe, expect, it, vi } from "vitest";
import { showProgress } from "./progress";

vi.mock("../api", () => ({ api: { cancelJob: () => Promise.resolve() } }));

describe("progress screen", () => {
  it("a_note_stays_while_claude_messages_replace_each_other", () => {
    const root = document.createElement("div");
    const view = showProgress(root);
    expect(root.querySelector<HTMLElement>(".running")!.hidden).toBe(true);
    view.setStep("Edit");
    view.note("Editing in progress");
    view.say("Clip 1 edited.");
    view.say("Clip 2 edited.");
    expect(root.querySelector<HTMLElement>(".running")!.hidden).toBe(false);
    expect(root.querySelector(".running")!.textContent).toBe("Editing in progress");
    expect(root.querySelector(".say")!.textContent).toBe("Clip 2 edited.");
    expect(root.querySelector(".current")?.textContent).toBe("Editing");
  });

  it("the_current_step_spins_until_the_pipeline_waits_for_the_user", () => {
    // A still screen during a long step looked as if the app had frozen.
    const root = document.createElement("div");
    const view = showProgress(root);
    view.setStep("Select");
    expect(root.querySelector(".current")!.classList.contains("waiting")).toBe(true);
    expect(root.querySelectorAll(".waiting").length).toBe(1);
    view.rest({ send: () => {}, back: () => {} });
    expect(root.querySelector(".waiting")).toBeNull();
  });
});
