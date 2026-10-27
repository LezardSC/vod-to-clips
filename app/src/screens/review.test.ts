// @vitest-environment happy-dom
import { describe, expect, it, vi } from "vitest";
import { type Clip } from "../api";
import { clipChangeMessage, showReview } from "./review";

vi.mock("@tauri-apps/api/core", () => ({ convertFileSrc: (path: string) => `asset://${path}` }));

const clip = (id: number): Clip => ({
  id,
  file: `C:\clips\${id}.mp4`,
  title: `title ${id}`,
  description: `description ${id}`,
  duration: 42,
});

function mount(clips: Clip[]) {
  const root = document.createElement("div");
  const send = vi.fn();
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
});
