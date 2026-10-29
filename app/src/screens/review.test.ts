// @vitest-environment happy-dom
import { beforeEach, describe, expect, it, vi } from "vitest";
import { type Clip } from "../api";
import { clipChangeMessage, showReview } from "./review";
import { stubObserver } from "./observer.fixture";

vi.mock("@tauri-apps/api/core", () => ({ convertFileSrc: (path: string) => `http://asset.localhost/${path}` }));
// Videos load as they near the screen: here every one is on screen.
beforeEach(() => stubObserver(true));

const clip = (id: number): Clip => ({
  id,
  file: `C:\clips\${id}.mp4`,
  title: `title ${id}`,
  description: `description ${id}`,
  duration: 42,
});

function mount(clips: Clip[], send = vi.fn(() => Promise.resolve())) {
  const root = document.createElement("div");
  const view = showReview(root, clips, { send, finish: () => {}, cancel: () => {} });
  view.setClips(clips);
  const sendButton = root.querySelector<HTMLButtonElement>("#send-clips")!;
  return { root, send, view, sendButton };
}

describe("review screen", () => {
  it("clip_change_message_lists_requests_and_note", () =>
    expect(clipChangeMessage([{ id: 3, text: "start 3 s earlier" }], "thanks")).toBe(
      "Clip changes: [3] start 3 s earlier; [note] thanks.",
    ));

  it("review_send_disabled_until_something_is_written", () => {
    const { root, sendButton } = mount([clip(1), clip(2)]);
    expect(sendButton.disabled).toBe(true);
    const box = root.querySelectorAll("textarea")[1];
    box.value = "cut the end";
    box.dispatchEvent(new Event("input", { bubbles: true }));
    expect(sendButton.disabled).toBe(false);
    box.value = "";
    box.dispatchEvent(new Event("input", { bubbles: true }));
    expect(sendButton.disabled).toBe(true);
    const note = root.querySelector<HTMLInputElement>("input[name=note]")!;
    note.value = "thanks";
    note.dispatchEvent(new Event("input", { bubbles: true }));
    expect(sendButton.disabled).toBe(false);
  });

  it("review_send_releases_videos", () => {
    const { root, send, sendButton } = mount([clip(1), clip(2)]);
    expect(root.querySelector("video")!.hasAttribute("src")).toBe(true);
    const box = root.querySelectorAll("textarea")[0];
    box.value = "cut the end";
    box.dispatchEvent(new Event("input", { bubbles: true }));
    sendButton.click();
    for (const video of root.querySelectorAll("video")) expect(video.hasAttribute("src")).toBe(false);
    expect(send).toHaveBeenCalledWith("Clip changes: [1] cut the end.");
  });

  it("review_videos_are_cache_busted", () => {
    const { root } = mount([clip(1)]);
    expect(root.querySelector("video")!.src).toContain("?v=");
    expect(root.querySelector(".moment")!.textContent).toContain("1. title 1");
  });

  it("review_round_keeps_every_reply", () => {
    const { root, view, sendButton } = mount([clip(1)]);
    const box = root.querySelector("textarea")!;
    box.value = "start 3 s earlier";
    box.dispatchEvent(new Event("input", { bubbles: true }));
    sendButton.click();
    view.say("Clip 1 now starts 3 s earlier, at 1:02:07.");
    view.say("The clips are updated.");
    const reply = root.querySelector(".reply")!.textContent!;
    expect(reply).toContain("1:02:07");
    expect(reply).toContain("updated");
    box.value = "shorter title";
    box.dispatchEvent(new Event("input", { bubbles: true }));
    sendButton.click();
    expect(root.querySelector(".reply")!.textContent).toBe("");
  });

  it("review_failed_send_puts_the_requests_back", async () => {
    const { root, sendButton } = mount([clip(1), clip(2)], vi.fn(() => Promise.reject(new Error("busy"))));
    const box = root.querySelectorAll("textarea")[1];
    box.value = "cut the end";
    box.dispatchEvent(new Event("input", { bubbles: true }));
    const note = root.querySelector<HTMLInputElement>("input[name=note]")!;
    note.value = "thanks";
    sendButton.click();
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(root.querySelectorAll("textarea")[1].value).toBe("cut the end");
    expect(note.value).toBe("thanks");
    expect(root.querySelector<HTMLElement>(".pending")!.hidden).toBe(true);
    expect(sendButton.disabled).toBe(false);
    for (const video of root.querySelectorAll("video")) expect(video.hasAttribute("src")).toBe(true);
  });
});
