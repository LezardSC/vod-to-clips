// @vitest-environment happy-dom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Clip, type Cue } from "../api";
import { clipChangeMessage, showReview } from "./review";
import { stubObserver } from "./observer.fixture";

vi.mock("@tauri-apps/api/core", () => ({ convertFileSrc: (path: string) => `http://asset.localhost/${path}` }));
const mocked = vi.hoisted(() => ({
  clipWords: vi.fn(async (_id: number): Promise<{ cues: Cue[] }> => ({ cues: [] })),
  editClip: vi.fn(),
  undoClip: vi.fn(),
  finishReview: vi.fn(async () => {}),
}));
vi.mock("../api", () => ({ api: mocked }));
// Videos load as they near the screen: here every one is on screen.
beforeEach(() => stubObserver(true));

const clip = (id: number): Clip => ({
  id,
  file: `C:\clips\${id}.mp4`,
  title: `title ${id}`,
  description: `description ${id}`,
  hook: `hook ${id}`,
  duration: 42,
  undo: 0,
});

function mount(clips: Clip[], send = vi.fn(() => Promise.resolve())) {
  const root = document.createElement("div");
  const finish = vi.fn();
  const fail = vi.fn();
  const view = showReview(root, clips, { send, finish, fail, cancel: () => {} });
  view.setClips(clips);
  const sendButton = root.querySelector<HTMLButtonElement>("#send-clips")!;
  return { root, send, view, sendButton, finish, fail };
}

const card = (root: HTMLElement, id: number) => root.querySelector<HTMLElement>(`.moment[data-id="${id}"]`)!;
const agentBox = (root: HTMLElement, id: number) => card(root, id).querySelector<HTMLTextAreaElement>("textarea[data-id]")!;
const tab = (root: HTMLElement, id: number, name: string) =>
  card(root, id).querySelector<HTMLButtonElement>(`.tabs [data-tab="${name}"]`)!;
const write = (box: HTMLTextAreaElement, text: string) => {
  box.value = text;
  box.dispatchEvent(new Event("input", { bubbles: true }));
};
/** An edit that renders until `done` is called (or `fail` rejects it). */
function rendering() {
  let done!: (c: Clip) => void;
  let fail!: (e: unknown) => void;
  const promise = new Promise<Clip>((resolve, reject) => {
    done = resolve;
    fail = reject;
  });
  return { promise, done, fail };
}
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));
/** Retitles clip `id` from its Text tab: one `editClip` call. */
function retitle(root: HTMLElement, id: number, title = "New title") {
  tab(root, id, "text").click();
  const input = card(root, id).querySelector<HTMLInputElement>('[name="post_title"]')!;
  input.value = title;
  input.dispatchEvent(new Event("input"));
  input.parentElement!.querySelector("button")!.click();
}

describe("review screen", () => {
  it("clip_change_message_lists_requests_and_note", () =>
    expect(clipChangeMessage([{ id: 3, text: "start 3 s earlier" }], "thanks")).toBe(
      "Clip changes: [3] start 3 s earlier; [note] thanks.",
    ));

  it("review_send_disabled_until_something_is_written", () => {
    const { root, sendButton } = mount([clip(1), clip(2)]);
    expect(sendButton.disabled).toBe(true);
    const box = agentBox(root, 2);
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
    const box = agentBox(root, 1);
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
    const box = agentBox(root, 1);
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
    const box = agentBox(root, 2);
    box.value = "cut the end";
    box.dispatchEvent(new Event("input", { bubbles: true }));
    const note = root.querySelector<HTMLInputElement>("input[name=note]")!;
    note.value = "thanks";
    sendButton.click();
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(agentBox(root, 2).value).toBe("cut the end");
    expect(note.value).toBe("thanks");
    expect(root.querySelector<HTMLElement>(".pending")!.hidden).toBe(true);
    expect(sendButton.disabled).toBe(false);
    for (const video of root.querySelectorAll("video")) expect(video.hasAttribute("src")).toBe(true);
  });

  describe("clip card", () => {
    afterEach(() => {
      vi.useRealTimers();
      mocked.editClip.mockReset();
      mocked.undoClip.mockReset();
      mocked.finishReview.mockClear();
      mocked.clipWords.mockClear();
    });

    it("tab_switch_keeps_agent_text_and_word_box", async () => {
      mocked.clipWords.mockResolvedValueOnce({
        cues: [{ ats: [1], text: "hello", whisper: "hello", state: "plain", streamer: false, voice: "streamer" }],
      });
      const { root } = mount([clip(1)]);
      tab(root, 1, "agent").click();
      write(agentBox(root, 1), "shorter please");
      tab(root, 1, "subtitles").click();
      await settle();
      card(root, 1).querySelector<HTMLButtonElement>(".word")!.click();
      const typed = card(root, 1).querySelector<HTMLInputElement>(".word-box input")!;
      typed.value = "hi";
      tab(root, 1, "trim").click();
      expect(agentBox(root, 1).value).toBe("shorter please");
      tab(root, 1, "subtitles").click();
      expect(card(root, 1).querySelector<HTMLElement>(".word-box")!.hidden).toBe(false);
      expect(card(root, 1).querySelector<HTMLInputElement>(".word-box input")!.value).toBe("hi");
      expect(mocked.clipWords).toHaveBeenCalledTimes(1);
    });

    it("set_clips_updates_card_in_place", () => {
      const { root, view } = mount([clip(1), clip(2)]);
      const before = card(root, 1);
      write(agentBox(root, 1), "cut the end");
      view.setClips([{ ...clip(1), duration: 30.5, undo: 2 }, clip(2)]);
      expect(card(root, 1)).toBe(before);
      expect(agentBox(root, 1).value).toBe("cut the end");
      expect(card(root, 1).querySelector(".moment-title")!.textContent).toContain("30.5 s");
      expect(card(root, 1).querySelector<HTMLButtonElement>(".undo")!.disabled).toBe(false);
      view.setClips([clip(2)]);
      expect(root.querySelectorAll(".moment").length).toBe(1);
    });

    it("queued_subtitle_changes_block_everything_else_until_applied", async () => {
      mocked.clipWords.mockResolvedValue({
        cues: [{ ats: [1], text: "hi", whisper: "hi", state: "plain", streamer: false, voice: "streamer" }],
      });
      const { root, sendButton, finish } = mount([clip(1)]);
      write(agentBox(root, 1), "shorter");
      expect(sendButton.disabled).toBe(false);
      tab(root, 1, "subtitles").click();
      await settle();
      card(root, 1).querySelector<HTMLButtonElement>(".word")!.click();
      card(root, 1).querySelector<HTMLButtonElement>('[data-action="drop"]')!.click();
      const finished = root.querySelector<HTMLButtonElement>("#finish")!;
      expect(sendButton.disabled).toBe(true);
      expect(finished.disabled).toBe(true);
      expect(card(root, 1).querySelector<HTMLButtonElement>(".undo")!.disabled).toBe(true);
      expect(card(root, 1).querySelector<HTMLElement>(".note:not(.pane *)")!.hidden).toBe(false);
      retitle(root, 1);
      expect(mocked.editClip).not.toHaveBeenCalled();
      tab(root, 1, "subtitles").click();
      mocked.editClip.mockResolvedValueOnce({ ...clip(1), undo: 1 });
      card(root, 1).querySelector<HTMLButtonElement>(".queue-bar button")!.click();
      await settle();
      expect(mocked.editClip).toHaveBeenCalledWith(1, { op: "words", edits: [{ op: "word", at: 1, action: "drop" }] });
      expect(sendButton.disabled).toBe(false);
      expect(finished.disabled).toBe(false);
      expect(finish).not.toHaveBeenCalled();
    });

    it("edit_releases_the_video_before_calling", () => {
      const { root } = mount([clip(1)]);
      let held: boolean | null = null;
      mocked.editClip.mockImplementation(() => {
        held = card(root, 1).querySelector("video")!.hasAttribute("src");
        return new Promise(() => {});
      });
      retitle(root, 1);
      expect(mocked.editClip).toHaveBeenCalledWith(1, { op: "text", field: "post_title", text: "New title" });
      expect(held).toBe(false);
    });

    it("card_locked_while_rendering_others_usable", async () => {
      const { root } = mount([clip(1), clip(2)]);
      const edit = rendering();
      mocked.editClip.mockReturnValueOnce(edit.promise);
      retitle(root, 1);
      const trims = (id: number) => [...card(root, id).querySelectorAll<HTMLButtonElement>(".trim button")];
      expect(trims(1).every((b) => b.disabled)).toBe(true);
      expect(card(root, 1).querySelector<HTMLElement>(".rendering")!.hidden).toBe(false);
      expect(trims(2).some((b) => b.disabled)).toBe(false);
      expect(card(root, 2).querySelector<HTMLElement>(".rendering")!.hidden).toBe(true);
      edit.done({ ...clip(1), title: "New title", undo: 1, file: "C:/clips/01_new.mp4" });
      await settle();
      expect(trims(1).some((b) => b.disabled)).toBe(false);
      expect(card(root, 1).querySelector<HTMLElement>(".rendering")!.hidden).toBe(true);
      expect(card(root, 1).querySelector(".moment-title")!.textContent).toContain("New title");
      expect(card(root, 1).querySelector("video")!.src).toContain("01_new.mp4?v=");
    });

    it("send_disabled_while_a_card_renders", async () => {
      const { root, sendButton } = mount([clip(1), clip(2)]);
      write(agentBox(root, 2), "cut the end");
      expect(sendButton.disabled).toBe(false);
      const edit = rendering();
      mocked.editClip.mockReturnValueOnce(edit.promise);
      retitle(root, 1);
      expect(sendButton.disabled).toBe(true);
      expect(root.querySelector<HTMLButtonElement>("#finish")!.disabled).toBe(true);
      edit.done(clip(1));
      await settle();
      expect(sendButton.disabled).toBe(false);
    });

    it("send_waits_for_a_trim_burst", async () => {
      vi.useFakeTimers();
      const { root, sendButton } = mount([clip(1)]);
      write(agentBox(root, 1), "cut the end");
      const edit = rendering();
      mocked.editClip.mockReturnValueOnce(edit.promise);
      card(root, 1).querySelector<HTMLButtonElement>('.trim button[data-edge="end"][data-step="0.5"]')!.click();
      expect(sendButton.disabled).toBe(true); // the render has not started yet
      await vi.advanceTimersByTimeAsync(1000);
      expect(mocked.editClip).toHaveBeenCalledWith(1, { op: "trim", start: 0, end: 0.5 });
      expect(sendButton.disabled).toBe(true);
      edit.done({ ...clip(1), duration: 42.5, undo: 1 });
      await vi.advanceTimersByTimeAsync(0);
      expect(sendButton.disabled).toBe(false);
      expect(card(root, 1).querySelector(".trim .length")!.textContent).toBe("42.5 s");
    });

    it("undo_waits_for_a_trim_burst", async () => {
      vi.useFakeTimers();
      const { root } = mount([{ ...clip(1), undo: 1 }]);
      const undo = card(root, 1).querySelector<HTMLButtonElement>(".undo")!;
      mocked.editClip.mockResolvedValueOnce({ ...clip(1), duration: 42.5, undo: 2 });
      card(root, 1).querySelector<HTMLButtonElement>('.trim button[data-edge="end"][data-step="0.5"]')!.click();
      // The burst is never dropped: Undo and the other tabs wait for it, the Trim tab stays usable.
      expect(undo.disabled).toBe(true);
      tab(root, 1, "text").click();
      expect(card(root, 1).querySelector<HTMLInputElement>('[name="post_title"]')!.disabled).toBe(true);
      expect(card(root, 1).querySelector<HTMLButtonElement>(".trim button")!.disabled).toBe(false);
      await vi.advanceTimersByTimeAsync(1000);
      expect(mocked.editClip).toHaveBeenCalledWith(1, { op: "trim", start: 0, end: 0.5 });
      await vi.advanceTimersByTimeAsync(0);
      expect(undo.disabled).toBe(false);
      expect(card(root, 1).querySelector<HTMLInputElement>('[name="post_title"]')!.disabled).toBe(false);
    });

    it("send_locks_the_cards_until_it_fails_or_the_round_ends", async () => {
      let refuse!: (e: unknown) => void;
      const send = vi.fn(() => new Promise<void>((_resolve, reject) => (refuse = reject)));
      const { root, view, sendButton } = mount([{ ...clip(1), undo: 1 }], send);
      const undo = card(root, 1).querySelector<HTMLButtonElement>(".undo")!;
      write(agentBox(root, 1), "cut the end");
      sendButton.click();
      expect(undo.disabled).toBe(true);
      expect(card(root, 1).querySelector<HTMLButtonElement>(".trim button")!.disabled).toBe(true);
      refuse("busy");
      await settle();
      expect(undo.disabled).toBe(false);
      expect(agentBox(root, 1).value).toBe("cut the end");
      // Sent: locked through the round, unlocked when it ends.
      mocked.undoClip.mockClear();
      send.mockImplementationOnce(() => Promise.resolve());
      sendButton.click();
      view.setBusy(true);
      view.setBusy(false);
      expect(undo.disabled).toBe(false);
      undo.click();
      expect(mocked.undoClip).toHaveBeenCalledTimes(1);
    });

    it("agent_round_reloads_only_changed_clips_once_unlocked", async () => {
      mocked.clipWords.mockResolvedValue({
        cues: [{ ats: [1], text: "hello", whisper: "hello", state: "plain", streamer: false, voice: "streamer" }],
      });
      const { root, view, sendButton } = mount([clip(1), clip(2)]);
      for (const id of [1, 2]) {
        tab(root, id, "subtitles").click();
        await settle();
        card(root, id).querySelector<HTMLButtonElement>(".word")!.click();
        card(root, id).querySelector<HTMLInputElement>(".word-box input")!.value = `typed ${id}`;
      }
      expect(mocked.clipWords).toHaveBeenCalledTimes(2);
      write(agentBox(root, 1), "cut the end");
      sendButton.click();
      view.setBusy(true);
      // The new clips arrive while the round still runs: nothing loads yet.
      view.setClips([{ ...clip(1), duration: 30, undo: 1 }, clip(2)]);
      await settle();
      expect(mocked.clipWords).toHaveBeenCalledTimes(2);
      view.setBusy(false);
      await settle();
      expect(mocked.clipWords).toHaveBeenCalledTimes(3);
      expect(mocked.clipWords).toHaveBeenLastCalledWith(1);
      // Clip 2 was untouched: its box and text stay; clip 1's word is still there, so its box stays too.
      for (const id of [1, 2])
        expect(card(root, id).querySelector<HTMLInputElement>(".word-box input")!.value).toBe(`typed ${id}`);
    });

    it("edit_error_shown_on_card_and_unlocked", async () => {
      const { root } = mount([clip(1), clip(2)]);
      const edit = rendering();
      mocked.editClip.mockReturnValueOnce(edit.promise);
      retitle(root, 1);
      edit.fail("the trim leaves nothing");
      await settle();
      const error = card(root, 1).querySelector<HTMLElement>(".card-error")!;
      expect(error.hidden).toBe(false);
      expect(error.textContent).toBe("the trim leaves nothing");
      expect(card(root, 1).querySelector(".moment-title")!.textContent).toContain("title 1");
      expect([...card(root, 1).querySelectorAll<HTMLButtonElement>(".trim button")].some((b) => b.disabled)).toBe(false);
      expect(card(root, 1).querySelector("video")!.hasAttribute("src")).toBe(true);
      expect(card(root, 2).querySelector<HTMLElement>(".card-error")!.hidden).toBe(true);
    });

    it("undo_disabled_at_zero_calls_undoClip_otherwise", async () => {
      const { root, view } = mount([clip(1)]);
      const undo = () => card(root, 1).querySelector<HTMLButtonElement>(".undo")!;
      expect(undo().disabled).toBe(true);
      view.setClips([{ ...clip(1), undo: 1 }]);
      expect(undo().disabled).toBe(false);
      mocked.undoClip.mockResolvedValueOnce({ ...clip(1), duration: 40 });
      undo().click();
      expect(mocked.undoClip).toHaveBeenCalledWith(1);
      await settle();
      expect(undo().disabled).toBe(true);
      expect(card(root, 1).querySelector(".moment-title")!.textContent).toContain("40.0 s");
    });

    it("round_busy_locks_manual_edits", () => {
      const { root, view } = mount([{ ...clip(1), undo: 1 }]);
      view.setBusy(true);
      expect(card(root, 1).querySelector<HTMLButtonElement>(".undo")!.disabled).toBe(true);
      expect([...card(root, 1).querySelectorAll<HTMLButtonElement>(".trim button")].every((b) => b.disabled)).toBe(true);
      view.setBusy(false);
      expect(card(root, 1).querySelector<HTMLButtonElement>(".undo")!.disabled).toBe(false);
    });

    it("finish_calls_finishReview_then_finish", async () => {
      const { root, finish } = mount([clip(1)]);
      let finishedFirst = false;
      mocked.finishReview.mockImplementationOnce(async () => {
        finishedFirst = finish.mock.calls.length === 0;
      });
      root.querySelector<HTMLButtonElement>("#finish")!.click();
      expect(mocked.finishReview).toHaveBeenCalledTimes(1);
      await settle();
      expect(finishedFirst).toBe(true);
      expect(finish).toHaveBeenCalledWith([clip(1)]);
    });

    it("finish_failure_goes_to_fail_and_keeps_the_screen", async () => {
      const { root, finish, fail } = mount([clip(1)]);
      mocked.finishReview.mockImplementationOnce(() => Promise.reject("busy"));
      root.querySelector<HTMLButtonElement>("#finish")!.click();
      await settle();
      expect(finish).not.toHaveBeenCalled();
      expect(fail).toHaveBeenCalledWith("busy");
      expect(root.querySelector<HTMLButtonElement>("#finish")!.disabled).toBe(false);
      expect(card(root, 1).querySelector("video")!.hasAttribute("src")).toBe(true);
    });
  });
});
