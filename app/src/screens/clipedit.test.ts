// @vitest-environment happy-dom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Clip, type ClipEdit, type Cue } from "../api";
import { t } from "../i18n";
import { QUEUED, REFRESH, SHOWN, TRIM_DEBOUNCE_MS, subtitlesTab, textTab, trimTab } from "./clipedit";

const mocked = vi.hoisted(() => ({ clipWords: vi.fn() }));
vi.mock("../api", () => ({ api: mocked }));

const clip = (over: Partial<Clip> = {}): Clip => ({
  id: 1,
  file: "C:/clips/01_a.mp4",
  title: "title",
  description: "description",
  hook: "the hook",
  duration: 42,
  undo: 0,
  ...over,
});
const cue = (at: number, text: string, state: Cue["state"] = "plain", streamer = false, voice: Cue["voice"] = "streamer"): Cue => ({
  ats: [at],
  text,
  whisper: text,
  state,
  streamer,
  voice,
});
const press = (pane: HTMLElement, selector: string) => pane.querySelector<HTMLButtonElement>(selector)!.click();

describe("clip edit tabs", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => {
    vi.useRealTimers();
    mocked.clipWords.mockReset();
  });

  it("word_box_switches_the_voice_to_the_other_one", async () => {
    mocked.clipWords.mockResolvedValue({ voices: true, cues: [cue(1, "hello"), cue(2, "bye", "plain", true, "content")] });
    const apply = vi.fn(async (_edit: ClipEdit) => true);
    const pane = subtitlesTab(clip(), apply);
    pane.dispatchEvent(new Event(SHOWN));
    await vi.advanceTimersByTimeAsync(0);
    press(pane, ".word:nth-child(1)");
    expect(pane.querySelector('button[data-action="set_streamer"]')).toBeNull();
    press(pane, 'button[data-action="set_content"]');
    expect(apply).not.toHaveBeenCalled(); // queued, not rendered
    press(pane, ".queue-bar button:first-child");
    expect(apply).toHaveBeenCalledWith({ op: "words", edits: [{ op: "word", at: 1, action: "set_content" }] });
    await vi.advanceTimersByTimeAsync(0);
    press(pane, ".word:nth-child(2)");
    expect(pane.querySelector('button[data-action="set_content"]')).toBeNull();
    expect(pane.querySelector('button[data-action="set_streamer"]')).not.toBeNull();
  });

  it("word_box_has_no_voice_switch_with_a_mic_track", async () => {
    mocked.clipWords.mockResolvedValue({ voices: false, cues: [cue(1, "hello")] });
    const pane = subtitlesTab(clip(), vi.fn(async (_edit: ClipEdit) => true));
    pane.dispatchEvent(new Event(SHOWN));
    await vi.advanceTimersByTimeAsync(0);
    press(pane, ".word");
    expect(pane.querySelector('button[data-action="set_content"]')).toBeNull();
  });

  it("trim_clicks_debounce_into_one_edit", async () => {
    const apply = vi.fn(async (_edit: ClipEdit) => true);
    const pane = trimTab(clip(), apply);
    for (let i = 0; i < 5; i++) press(pane, 'button[data-edge="end"][data-step="0.1"]');
    await vi.advanceTimersByTimeAsync(TRIM_DEBOUNCE_MS - 1);
    expect(apply).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    expect(apply).toHaveBeenCalledTimes(1);
    const edit = apply.mock.calls[0][0] as Extract<ClipEdit, { op: "trim" }>;
    expect(edit.op).toBe("trim");
    expect(edit.start).toBe(0);
    expect(edit.end).toBeCloseTo(0.5);
  });

  it("trim_preview_shows_new_length", () => {
    const pane = trimTab(clip(), vi.fn(async (_edit: ClipEdit) => true));
    expect(pane.querySelector(".length")!.textContent).toBe("42.0 s");
    press(pane, 'button[data-edge="end"][data-step="0.5"]');
    expect(pane.querySelector(".length")!.textContent).toBe("42.0 s → 42.5 s");
    press(pane, 'button[data-edge="start"][data-step="-0.1"]');
    expect(pane.querySelector(".length")!.textContent).toBe("42.0 s → 42.4 s");
  });

  it("trim_explains_its_buttons_above_them", () => {
    const pane = trimTab(clip(), vi.fn(async (_edit: ClipEdit) => true));
    const help = pane.firstElementChild!;
    expect(help.textContent).toBe(t("trimHelp"));
    expect(help.compareDocumentPosition(pane.querySelector("button")!)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  });

  it("trim_minus_shortens_and_plus_lengthens_on_both_edges", () => {
    const length = (edge: string, step: string) => {
      const pane = trimTab(clip(), vi.fn(async (_edit: ClipEdit) => true));
      press(pane, `button[data-edge="${edge}"][data-step="${step}"]`);
      return pane.querySelector(".length")!.textContent;
    };
    expect(length("start", "-0.5")).toBe("42.0 s → 41.5 s");
    expect(length("end", "-0.5")).toBe("42.0 s → 41.5 s");
    expect(length("start", "0.5")).toBe("42.0 s → 42.5 s");
    expect(length("end", "0.5")).toBe("42.0 s → 42.5 s");
  });

  it("trim_burst_on_both_edges_is_one_edit", async () => {
    const apply = vi.fn(async (_edit: ClipEdit) => true);
    const pane = trimTab(clip(), apply);
    press(pane, 'button[data-edge="start"][data-step="-0.5"]');
    press(pane, 'button[data-edge="end"][data-step="0.1"]');
    await vi.advanceTimersByTimeAsync(TRIM_DEBOUNCE_MS);
    // The edit moves the edges on the timeline: a start 0.5 s later is what shortens by 0.5 s.
    expect(apply.mock.calls.map((c) => c[0])).toEqual([{ op: "trim", start: 0.5, end: 0.1 }]);
  });

  it("trim_clicks_that_cancel_out_leave_nothing_pending", async () => {
    const apply = vi.fn(async (_edit: ClipEdit) => true);
    const pane = trimTab(clip(), apply);
    for (let i = 0; i < 5; i++) press(pane, 'button[data-edge="end"][data-step="0.1"]');
    expect(pane.classList.contains("pending")).toBe(true);
    press(pane, 'button[data-edge="end"][data-step="-0.5"]');
    expect(pane.querySelector(".length")!.textContent).toBe("42.0 s");
    expect(pane.classList.contains("pending")).toBe(false);
    await vi.advanceTimersByTimeAsync(TRIM_DEBOUNCE_MS);
    expect(apply).not.toHaveBeenCalled();
  });

  it("word_box_actions_queue_word_edits_until_apply", async () => {
    mocked.clipWords.mockResolvedValue({ cues: [cue(1.5, "hello"), cue(2.25, "word")] });
    const apply = vi.fn(async (_edit: ClipEdit) => true);
    const pane = subtitlesTab(clip(), apply);
    const queued = vi.fn();
    pane.addEventListener(QUEUED, queued);
    pane.dispatchEvent(new Event(SHOWN));
    await vi.advanceTimersByTimeAsync(0);
    expect(mocked.clipWords).toHaveBeenCalledWith(1);
    const words = pane.querySelectorAll<HTMLButtonElement>(".word");
    expect([...words].map((w) => w.textContent)).toEqual(["hello", "word"]);
    const bar = pane.querySelector<HTMLElement>(".queue-bar")!;
    expect(bar.hidden).toBe(true);
    words[1].click();
    const box = pane.querySelector<HTMLElement>(".word-box")!;
    expect(box.hidden).toBe(false);
    const fix = box.querySelector<HTMLButtonElement>('[data-action="fix"]')!;
    expect(fix.disabled).toBe(true); // nothing typed yet
    // Only a word the streamer edited offers a reset.
    expect(box.querySelector('[data-action="reset"]')).toBeNull();
    const input = box.querySelector("input")!;
    input.value = "world";
    input.dispatchEvent(new Event("input"));
    fix.click();
    expect(box.hidden).toBe(true);
    expect(words[1].classList.contains("queued")).toBe(true);
    expect(words[1].textContent).toBe("world");
    expect(bar.hidden).toBe(false);
    expect(queued).toHaveBeenCalledTimes(1);
    words[0].click();
    press(box, '[data-action="censor"]');
    expect(queued).toHaveBeenCalledTimes(1); // only the first edit and the last discard announce
    expect(pane.querySelector(".queue-bar button")!.textContent).toBe(t("applySubs", { n: 2 }));
    expect(apply).not.toHaveBeenCalled();
    press(pane, ".queue-bar button:first-child");
    expect(apply).toHaveBeenCalledWith({
      op: "words",
      edits: [
        { op: "word", at: 2.25, action: "fix", text: "world" },
        { op: "word", at: 1.5, action: "censor" },
      ],
    });
    await vi.advanceTimersByTimeAsync(0);
    expect(bar.hidden).toBe(true);
    expect(pane.classList.contains("queued")).toBe(false);
    expect(queued).toHaveBeenCalledTimes(2);
  });

  it("failed_apply_keeps_the_queue_and_discard_empties_it", async () => {
    mocked.clipWords.mockResolvedValue({ cues: [cue(1.5, "hello")] });
    const apply = vi.fn(async (_edit: ClipEdit) => false);
    const pane = subtitlesTab(clip(), apply);
    pane.dispatchEvent(new Event(SHOWN));
    await vi.advanceTimersByTimeAsync(0);
    press(pane, ".word");
    press(pane, '[data-action="drop"]');
    press(pane, ".queue-bar button:first-child");
    await vi.advanceTimersByTimeAsync(0);
    expect(pane.querySelector<HTMLElement>(".queue-bar")!.hidden).toBe(false);
    press(pane, ".queue-bar button:last-child");
    await vi.advanceTimersByTimeAsync(0);
    expect(pane.querySelector<HTMLElement>(".queue-bar")!.hidden).toBe(true);
    expect(pane.querySelector(".word.queued")).toBeNull();
    expect(apply).toHaveBeenCalledTimes(1);
  });

  it("uncensor_hidden_for_auto", async () => {
    mocked.clipWords.mockResolvedValue({
      cues: [cue(1, "f***", "auto"), cue(2, "s***", "censored", true), cue(3, "gone", "dropped")],
    });
    const pane = subtitlesTab(clip(), vi.fn(async (_edit: ClipEdit) => true));
    pane.dispatchEvent(new Event(SHOWN));
    await vi.advanceTimersByTimeAsync(0);
    const words = pane.querySelectorAll<HTMLButtonElement>(".word");
    const box = pane.querySelector<HTMLElement>(".word-box")!;
    const actions = () => [...box.querySelectorAll<HTMLButtonElement>("button")].map((b) => b.dataset.action);
    words[0].click();
    expect(actions()).not.toContain("uncensor");
    expect(actions()).not.toContain("censor");
    words[1].click();
    expect(actions()).toContain("uncensor");
    expect(actions()).toContain("reset");
    words[2].click();
    expect(actions()).toEqual(["reset"]); // Restore
    expect(box.querySelector("button")!.textContent).toBe("Restore");
  });

  it("subtitles_reload_after_a_render", async () => {
    mocked.clipWords.mockResolvedValue({ cues: [cue(1, "a")] });
    const pane = subtitlesTab(clip(), vi.fn(async (_edit: ClipEdit) => true));
    pane.dispatchEvent(new Event(SHOWN));
    pane.dispatchEvent(new Event(SHOWN));
    await vi.advanceTimersByTimeAsync(0);
    expect(mocked.clipWords).toHaveBeenCalledTimes(1);
    pane.dispatchEvent(new CustomEvent(REFRESH, { detail: { clip: true } }));
    await vi.advanceTimersByTimeAsync(0);
    expect(mocked.clipWords).toHaveBeenCalledTimes(2);
  });

  it("subtitles_wait_for_the_card_to_take_edits_and_keep_the_open_word", async () => {
    mocked.clipWords.mockResolvedValue({ cues: [cue(1, "hello"), cue(2, "word")] });
    const card = document.createElement("article");
    const pane = subtitlesTab(clip(), vi.fn(async (_edit: ClipEdit) => true));
    card.append(pane);
    pane.dispatchEvent(new Event(SHOWN));
    await vi.advanceTimersByTimeAsync(0);
    pane.querySelectorAll<HTMLButtonElement>(".word")[1].click();
    pane.querySelector<HTMLInputElement>(".word-box input")!.value = "world";
    // The clip changed while an agent round still runs: nothing loads, the old words are not clickable.
    card.classList.add("locked");
    pane.dispatchEvent(new CustomEvent(REFRESH, { detail: { clip: true } }));
    await vi.advanceTimersByTimeAsync(0);
    expect(mocked.clipWords).toHaveBeenCalledTimes(1);
    card.classList.remove("locked");
    pane.dispatchEvent(new CustomEvent(REFRESH, { detail: { clip: false } }));
    // Unlocked, but the words are still those of the old clip until the new ones arrive.
    expect([...pane.querySelectorAll<HTMLButtonElement>(".word")].every((w) => w.disabled)).toBe(true);
    await vi.advanceTimersByTimeAsync(0);
    expect(mocked.clipWords).toHaveBeenCalledTimes(2);
    expect([...pane.querySelectorAll<HTMLButtonElement>(".word")].some((w) => w.disabled)).toBe(false);
    // The word is still there: its box stays open with what was typed.
    expect(pane.querySelector<HTMLElement>(".word-box")!.hidden).toBe(false);
    expect(pane.querySelector<HTMLInputElement>(".word-box input")!.value).toBe("world");
    expect(pane.querySelector(".word.selected")!.textContent).toBe("word");
    // The word is gone: the box closes with a note.
    mocked.clipWords.mockResolvedValue({ cues: [cue(1, "hello")] });
    pane.dispatchEvent(new CustomEvent(REFRESH, { detail: { clip: true } }));
    await vi.advanceTimersByTimeAsync(0);
    expect(pane.querySelector<HTMLElement>(".word-box")!.hidden).toBe(true);
    expect(pane.querySelector<HTMLElement>(".note")!.hidden).toBe(false);
  });

  it("title_change_sends_text_edit", () => {
    const apply = vi.fn(async (_edit: ClipEdit) => true);
    const c = clip();
    const pane = textTab(c, apply);
    const hook = pane.querySelector<HTMLInputElement>('[name="hook"]')!;
    expect(hook.value).toBe("the hook");
    const title = pane.querySelector<HTMLInputElement>('[name="post_title"]')!;
    const go = title.parentElement!.querySelector("button")!;
    expect(go.disabled).toBe(true);
    title.value = "  New title ";
    title.dispatchEvent(new Event("input"));
    expect(go.disabled).toBe(false);
    go.click();
    expect(apply).toHaveBeenCalledWith({ op: "text", field: "post_title", text: "New title" });
    // The card updates its clip: an untouched field follows it, a field being typed in keeps its text.
    hook.value = "typing";
    Object.assign(c, { title: "New title", hook: "new hook", description: "new description" });
    pane.dispatchEvent(new CustomEvent(REFRESH, { detail: { clip: true } }));
    expect(hook.value).toBe("typing");
    expect(pane.querySelector<HTMLTextAreaElement>('[name="post_description"]')!.value).toBe("new description");
    expect(go.disabled).toBe(true);
  });
});
