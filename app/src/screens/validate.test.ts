// @vitest-environment happy-dom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  changeMessage,
  changeRequests,
  type Moment,
  nextRound,
  renderMoments,
  selectedIds,
  showValidate,
} from "./validate";
import { TRIM_DEBOUNCE_MS } from "./clipedit";
import { stubObserver } from "./observer.fixture";

const mocked = vi.hoisted(() => ({ trimMoment: vi.fn() }));
vi.mock("../api", () => ({ api: mocked }));
vi.mock("@tauri-apps/api/core", () => ({ convertFileSrc: (path: string) => `http://asset.localhost/${path}` }));
// Videos load as they near the screen: here every one is on screen.
beforeEach(() => stubObserver(true));

const moment = (id: number, over: Partial<Moment> = {}): Moment => ({
  id,
  type: "funny",
  type_label: "Funny",
  hook: `hook ${id}`,
  summary: "",
  excerpt: "",
  start: 0,
  end: 10,
  when: "00:01:00",
  low_confidence: false,
  preview: "C:\\clips\\_validation\\previews\\1.mp4",
  still: null,
  debug: null,
  ...over,
});

function mount(moments: Moment[]) {
  const root = document.createElement("div");
  const validate = document.createElement("button");
  renderMoments(root, validate, moments, () => {});
  return { root, validate };
}

describe("validate screen", () => {
  it("selection_message_lists_checked_ids", () => {
    const { root } = mount([moment(1), moment(3), moment(5), moment(7)]);
    const boxes = root.querySelectorAll<HTMLInputElement>("input[type=checkbox]");
    boxes[0].checked = true;
    boxes[1].checked = true;
    boxes[2].checked = true;
    expect(selectedIds(root)).toEqual([1, 3, 5]);
  });

  it("no_selection_disables_validate", () => {
    const { root, validate } = mount([moment(1), moment(2)]);
    expect(validate.disabled).toBe(true);
    const box = root.querySelector<HTMLInputElement>("input[type=checkbox]")!;
    box.checked = true;
    box.dispatchEvent(new Event("change", { bubbles: true }));
    expect(validate.disabled).toBe(false);
    box.checked = false;
    box.dispatchEvent(new Event("change", { bubbles: true }));
    expect(validate.disabled).toBe(true);
  });

  it("low_confidence_moment_shows_layout_warning", () => {
    const { root } = mount([moment(1), moment(2, { low_confidence: true })]);
    const cards = root.querySelectorAll(".moment");
    expect(cards[0].querySelector(".warn")).toBeNull();
    expect(cards[1].querySelector(".warn")?.textContent).toContain("framing");
  });

  it("empty_moments_shows_empty_state", () => {
    const { root, validate } = mount([]);
    expect(root.querySelector(".empty")?.textContent).toContain("No moment");
    expect(validate.disabled).toBe(true);
  });

  it("still_sits_beside_the_video_instead_of_being_its_poster", () => {
    const { root } = mount([moment(1, { still: "C:\\clips\\_validation\\stills\\1.png" })]);
    const video = root.querySelector("video")!;
    expect(video.hasAttribute("poster")).toBe(false);
    expect(video.getAttribute("controlsList")).toContain("nofullscreen");
    expect(root.querySelector(".media img.still")?.getAttribute("src")).toContain("stills");
  });

  it("a_change_request_enables_validate_and_renames_it", () => {
    const { root, validate } = mount([moment(1), moment(2)]);
    const box = root.querySelectorAll("textarea")[1];
    box.value = "start 10 s earlier";
    box.dispatchEvent(new Event("input", { bubbles: true }));
    expect(validate.disabled).toBe(false);
    expect(validate.textContent).toBe("Ask for a new preview");
    expect(validate.classList.contains("changes")).toBe(true);
    expect(changeRequests(root)).toEqual([{ id: 2, text: "start 10 s earlier" }]);
    box.value = "";
    box.dispatchEvent(new Event("input", { bubbles: true }));
    expect(validate.textContent).toBe("Validate and start editing");
    expect(validate.classList.contains("changes")).toBe(false);
  });

  it("change_message_merges_every_request", () => {
    expect(changeMessage([1, 2], [{ id: 2, text: "camera at the bottom" }], "there is a moment around 2:28:20")).toBe(
      "Changes: [2] camera at the bottom; [note] there is a moment around 2:28:20. Keeping for now: 1, 2.",
    );
    expect(changeMessage([], [], "live")).toBe("Changes: [note] live. Keeping for now: none.");
  });

  it("next_round_keeps_kept_and_new_moments", () => {
    const all = [moment(1), moment(2), moment(3), moment(4)];
    expect(nextRound(all, null, new Set([1, 2, 3]))).toEqual(all);
    expect(nextRound(all, new Set([1, 3]), new Set([1, 2, 3])).map((m) => m.id)).toEqual([1, 3, 4]);
  });

  it("validate_sends_one_change_message_then_shows_the_kept_moments_checked", () => {
    const root = document.createElement("div");
    const confirm = vi.fn();
    const send = vi.fn();
    const view = showValidate(root, { confirm, send, cancel: () => {} });
    view.setMoments([moment(1), moment(2), moment(3)]);
    const boxes = root.querySelectorAll<HTMLInputElement>("input[type=checkbox]");
    boxes[0].checked = true;
    root.querySelectorAll("textarea")[2].value = "camera at the bottom";
    root.querySelectorAll("textarea")[2].dispatchEvent(new Event("input", { bubbles: true }));
    root.querySelector("form")!.dispatchEvent(new Event("submit", { cancelable: true }));
    expect(confirm).not.toHaveBeenCalled();
    expect(send).toHaveBeenCalledWith("Changes: [3] camera at the bottom. Keeping for now: 1.");

    view.setMoments([moment(1), moment(2), moment(3)]);
    expect(selectedIds(root)).toEqual([1, 3]);
    expect(root.querySelectorAll(".moment").length).toBe(2);

    root.querySelector("form")!.dispatchEvent(new Event("submit", { cancelable: true }));
    expect(confirm).toHaveBeenCalledWith([1, 3]);
  });

  it("the_end_of_a_change_round_says_the_new_preview_is_ready_and_scrolls_up", () => {
    const root = document.createElement("div");
    const scroll = vi.spyOn(window, "scrollTo").mockImplementation(() => {});
    const view = showValidate(root, { confirm: () => {}, send: () => {}, cancel: () => {} });
    view.setMoments([moment(1), moment(2)]);
    view.say("2 moments. Which ones to keep?");
    const notice = root.querySelector<HTMLElement>(".notice")!;
    expect(notice.hidden).toBe(true);

    root.querySelectorAll("textarea")[0].value = "start earlier";
    root.querySelectorAll("textarea")[0].dispatchEvent(new Event("input", { bubbles: true }));
    root.querySelector("form")!.dispatchEvent(new Event("submit", { cancelable: true }));
    view.setBusy(true);
    // The wait is said by the button only: the top of the page stays quiet.
    expect(notice.hidden).toBe(true);

    view.say("Clip 1: start moved 5 s earlier.");
    view.setMoments([moment(1), moment(2)]);
    view.setBusy(false);
    expect(notice.hidden).toBe(false);
    expect(notice.querySelector("p")!.textContent).toContain("The new preview is ready");
    // The reply is tucked away under the notice instead of filling the chat log.
    expect(notice.querySelector("details")!.textContent).toContain("start moved");
    expect(notice.querySelector("details")!.open).toBe(false);
    expect(root.querySelector(".log")!.textContent).not.toContain("start moved");
    expect(scroll).toHaveBeenCalled();

    // A question stays visible: the streamer has to answer it.
    root.querySelector<HTMLInputElement>("input[name=text]")!.value = "another moment around 1:00:00";
    root.querySelector("input[name=text]")!.dispatchEvent(new Event("input", { bubbles: true }));
    root.querySelector("form")!.dispatchEvent(new Event("submit", { cancelable: true }));
    view.setBusy(true);
    view.say("I find nothing around 1:00:00, do you mean 1:10:00?");
    view.setBusy(false);
    expect(notice.querySelector("details")!.open).toBe(true);
    expect(notice.querySelector("details")!.textContent).not.toContain("start moved");
    scroll.mockRestore();
  });

  it("a_change_round_waits_next_to_the_button_without_echoing_the_protocol_message", () => {
    const root = document.createElement("div");
    const view = showValidate(root, { confirm: () => {}, send: () => {}, cancel: () => {} });
    view.setMoments([moment(1)]);
    const pending = root.querySelector<HTMLElement>(".chat .pending")!;
    expect(pending.hidden).toBe(true);

    root.querySelectorAll("textarea")[0].value = "start earlier";
    root.querySelectorAll("textarea")[0].dispatchEvent(new Event("input", { bubbles: true }));
    root.querySelector("form")!.dispatchEvent(new Event("submit", { cancelable: true }));
    view.setBusy(true);
    // The streamer clicked at the bottom of the page: the wait is said there too.
    expect(pending.hidden).toBe(false);
    expect(pending.textContent).toContain("Claude is preparing the new preview");
    expect(pending.classList.contains("waiting")).toBe(true);
    expect(root.querySelector(".log")!.textContent).not.toContain("Changes:");

    view.setBusy(false);
    expect(pending.hidden).toBe(true);
  });

  it("claudes_message_outside_a_round_is_tucked_away_unless_it_asks_something", () => {
    const root = document.createElement("div");
    const view = showValidate(root, { confirm: () => {}, send: () => {}, cancel: () => {} });
    view.setMoments([moment(1)]);
    view.say("12 moments. Which ones to keep?");
    expect(root.querySelector<HTMLDetailsElement>(".log details")!.open).toBe(true);
    view.say("I am stuck on the moments check, so the preview did not start.");
    const said = root.querySelector<HTMLDetailsElement>(".log details")!;
    expect(said.open).toBe(false);
    expect(said.textContent).toContain("stuck");
  });

  it("only_claudes_last_message_is_shown", () => {
    const root = document.createElement("div");
    const view = showValidate(root, { confirm: () => {}, send: () => {}, cancel: () => {} });
    view.setMoments([moment(1)]);
    view.say("I check the moments, then compute the layouts.");
    view.say("1 moment. Which ones to keep?");
    expect(root.querySelector(".log p")!.textContent).toBe("1 moment. Which ones to keep?");

    root.querySelectorAll("textarea")[0].value = "start earlier";
    root.querySelectorAll("textarea")[0].dispatchEvent(new Event("input", { bubbles: true }));
    root.querySelector("form")!.dispatchEvent(new Event("submit", { cancelable: true }));
    view.setBusy(true);
    view.say("I move the start.");
    view.say("Clip 1 now starts 5 s earlier.");
    view.setBusy(false);
    expect(root.querySelector(".notice details")!.textContent).not.toContain("I move the start.");
    expect(root.querySelector(".notice details")!.textContent).toContain("5 s earlier");
  });

  describe("trim", () => {
    beforeEach(() => vi.useFakeTimers());
    afterEach(() => {
      vi.useRealTimers();
      mocked.trimMoment.mockReset();
    });
    const setup = () => {
      const root = document.createElement("div");
      const view = showValidate(root, { confirm: () => {}, send: () => {}, cancel: () => {} });
      view.setMoments([moment(1, { still: "C:\\s.png" })]);
      const box = root.querySelector<HTMLInputElement>("input[type=checkbox]")!;
      box.checked = true;
      box.dispatchEvent(new Event("change", { bubbles: true }));
      const click = (edge: string, step: string) =>
        root.querySelector<HTMLButtonElement>(`button[data-edge=${edge}][data-step="${step}"]`)!.click();
      return { root, click, send: root.querySelector<HTMLButtonElement>("#validate")! };
    };

    it("a_burst_of_clicks_moves_the_moment_once_and_shows_its_new_files", async () => {
      mocked.trimMoment.mockResolvedValue(moment(1, { end: 10.5, when: "00:01:00", still: "C:\\s.png" }));
      const { root, click, send } = setup();
      expect(send.disabled).toBe(false);
      click("end", "0.1");
      click("end", "0.1");
      expect(root.querySelector(".length")?.textContent).toBe("10.0 s → 10.2 s");
      expect(send.disabled).toBe(true); // the round waits for the render
      expect(mocked.trimMoment).not.toHaveBeenCalled();
      const video = root.querySelector("video")!;
      await vi.advanceTimersByTimeAsync(TRIM_DEBOUNCE_MS);
      expect(mocked.trimMoment).toHaveBeenCalledTimes(1);
      expect(mocked.trimMoment).toHaveBeenCalledWith(1, 0, 0.2);
      expect(root.querySelector("video")).not.toBe(video);
      expect(root.querySelector(".length")?.textContent).toBe("10.5 s");
      expect(send.disabled).toBe(false);
    });

    it("a_refused_trim_shows_the_error_and_unlocks_the_card", async () => {
      mocked.trimMoment.mockRejectedValue("the start cannot go that close to the end of the moment");
      const { root, click, send } = setup();
      click("start", "0.5");
      await vi.advanceTimersByTimeAsync(TRIM_DEBOUNCE_MS);
      expect(root.querySelector(".card-error")?.textContent).toContain("cannot go that close");
      expect(root.querySelector<HTMLElement>(".card-error")!.hidden).toBe(false);
      expect(root.querySelector(".moment.locked")).toBeNull();
      expect(send.disabled).toBe(false);
    });

    it("a_burst_on_both_edges_is_one_trim", async () => {
      mocked.trimMoment.mockResolvedValue(moment(1));
      const { click } = setup();
      click("start", "-0.5");
      click("end", "0.1");
      await vi.advanceTimersByTimeAsync(TRIM_DEBOUNCE_MS);
      expect(mocked.trimMoment.mock.calls).toEqual([[1, -0.5, 0.1]]);
    });

    it("the_video_is_released_while_its_file_is_made_again", async () => {
      let srcDuring: string | null = "unset";
      const { root, click } = setup();
      const video = root.querySelector("video")!;
      mocked.trimMoment.mockImplementation(async () => {
        srcDuring = video.getAttribute("src");
        return moment(1);
      });
      video.src = "http://asset.localhost/held.mp4";
      click("end", "0.1");
      await vi.advanceTimersByTimeAsync(TRIM_DEBOUNCE_MS);
      expect(srcDuring).toBeNull();
    });

    it("a_refused_trim_gives_the_video_back", async () => {
      mocked.trimMoment.mockRejectedValue("no");
      const { root, click } = setup();
      const video = root.querySelector("video")!;
      click("end", "0.1");
      await vi.advanceTimersByTimeAsync(TRIM_DEBOUNCE_MS);
      expect(root.querySelector("video")).not.toBe(video); // a new player: the old one was released
      expect(root.querySelector("video")!.getAttribute("src")).toContain("?v=");
    });

    it("trim_buttons_are_disabled_while_claude_works", () => {
      const root = document.createElement("div");
      const view = showValidate(root, { confirm: () => {}, send: () => {}, cancel: () => {} });
      view.setMoments([moment(1)]);
      const disabled = () => [...root.querySelectorAll<HTMLButtonElement>(".pane.trim button")].map((b) => b.disabled);
      view.setBusy(true);
      expect(disabled().every(Boolean)).toBe(true);
      view.setBusy(false);
      expect(disabled().some(Boolean)).toBe(false);
    });
  });
});
