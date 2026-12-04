import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createDemo, joinPath, type DemoData, type Scenario } from "./backend";

const DATA: DemoData = {
  offset: null,
  moments: [
    {
      id: 1, type: "joke_pause", type_label: "Blague", hook: "h", summary: "s", excerpt: "e", start: 1, end: 2,
      when: "0:01", low_confidence: false, preview: "out/_validation/previews/1.mp4",
      still: "out/_validation/stills/1.png", debug: null,
    },
  ],
  clips: [],
};

const EVENTS = ["phase", "step", "say", "progress", "quota", "moments", "done", "setup_progress", "resume", "clips"];

async function start(scenario: Scenario, data: DemoData | null = DATA) {
  const events: [string, any][] = [];
  const demo = createDemo({
    scenario,
    root: "C:\\demo",
    load: () => (data ? Promise.resolve(data) : Promise.reject(404)),
    stepMs: 0,
  });
  for (const name of EVENTS) await demo.on(name, (p) => events.push([name, p]));
  return { demo, events };
}

/** The app's startup: setup, then the Claude check until Ready; then the autoplay runs. */
async function boot(scenario: Scenario, data: DemoData | null = DATA) {
  const s = await start(scenario, data);
  const setup = s.demo.api.runSetup();
  await vi.runAllTimersAsync();
  await setup;
  await s.demo.api.claudeStatus();
  await vi.runAllTimersAsync();
  return s;
}

const phases = (events: [string, any][]) => events.filter(([n]) => n === "phase").map(([, p]) => p);
const kinds = (events: [string, any][]) => phases(events).map((p) => p.phase.kind);
const tail = <T>(xs: T[]): T => xs[xs.length - 1];
const last = (events: [string, any][], name: string) => tail(events.filter(([n]) => n === name))?.[1];

describe("demo backend", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("validate_autoplays_to_validation_with_rooted_paths", async () => {
    const { events } = await boot("validate");
    expect(kinds(events)).toEqual(["Preparing", "Selecting", "Validating"]);
    expect(tail(phases(events)).busy).toBe(false);
    expect(last(events, "moments").moments[0].preview).toBe("C:\\demo\\out\\_validation\\previews\\1.mp4");
    expect(last(events, "moments").moments[0].debug).toBeNull();
    expect(events.map(([n]) => n)).toContain("quota");
  });

  it("vod_stays_on_the_vod_screen", async () => {
    const { events } = await boot("vod");
    expect(kinds(events)).toEqual([]);
  });

  it("progress_stops_while_selecting", async () => {
    const { events } = await boot("progress");
    expect(tail(phases(events))).toEqual({ phase: { kind: "Selecting" }, busy: true });
    expect(events.map(([n]) => n)).not.toContain("moments");
  });

  it("failed_quota_reports_a_quota_failure", async () => {
    const { events } = await boot("failed-quota");
    expect(tail(phases(events)).phase).toMatchObject({ kind: "Failed", data: { reason: "Quota" } });
  });

  it("failed_login_has_no_detail", async () => {
    const { events } = await boot("failed-login");
    expect(tail(phases(events)).phase.data).toMatchObject({ reason: "Login", detail: null });
  });

  it("failed_login_then_goes_through_the_login_screen", async () => {
    // main.ts re-runs claudeReady() on a Login failure: it must stop on NotLoggedIn, not bounce to the VOD screen.
    const { demo } = await boot("failed-login");
    expect((await demo.api.claudeStatus()).kind).toBe("NotLoggedIn");
    expect((await demo.api.claudeStatus()).kind).toBe("Ready");
  });

  it("missing_snapshot_fails_with_the_snapshot_hint", async () => {
    const { events } = await boot("validate", null);
    const failed = tail(phases(events)).phase;
    expect(failed).toMatchObject({ kind: "Failed", data: { reason: "Factory" } });
    expect(failed.data.message).toContain("demo-snapshot");
  });

  it("start_job_without_snapshot_resolves_and_fails", async () => {
    const { demo, events } = await start("vod", null);
    const job = demo.api.startJob("x.mp4", null, null, null, null);
    await vi.runAllTimersAsync();
    await expect(job).resolves.toBeUndefined();
    expect(tail(phases(events)).phase.kind).toBe("Failed");
  });

  it("setup_error_rejects_once_then_resolves", async () => {
    const { demo } = await start("setup-error");
    const first = demo.api.runSetup();
    const caught = first.then(() => "", (e) => String(e));
    await vi.runAllTimersAsync();
    expect((await caught).split("\n")).toHaveLength(2);
    const second = demo.api.runSetup();
    await vi.runAllTimersAsync();
    await expect(second).resolves.toBeUndefined();
  });

  it("setup_never_finishes", async () => {
    const { demo, events } = await start("setup");
    let done = false;
    void demo.api.runSetup().then(() => (done = true));
    await vi.runAllTimersAsync();
    expect(done).toBe(false);
    expect(events.filter(([n]) => n === "setup_progress").map(([, p]) => p.fraction)).toEqual([0.3, 0.6]);
  });

  it("login_is_not_logged_in_then_ready", async () => {
    const { demo } = await start("login");
    expect((await demo.api.claudeStatus()).kind).toBe("NotLoggedIn");
    await demo.api.openClaudeLogin();
    expect((await demo.api.claudeStatus()).kind).toBe("Ready");
  });

  it("claude_missing_then_ready", async () => {
    const { demo } = await start("claude-missing");
    expect((await demo.api.claudeStatus()).kind).toBe("Missing");
    expect((await demo.api.claudeStatus()).kind).toBe("Ready");
  });

  it("chat_in_validation_refreshes_moments", async () => {
    const { demo, events } = await boot("validate");
    events.length = 0;
    const sent = demo.api.sendMessage("keep 1");
    await vi.runAllTimersAsync();
    await sent;
    expect(events.map(([n, p]) => (n === "phase" ? `${p.phase.kind}:${p.busy}` : n))).toEqual([
      "Validating:true", "say", "moments", "Validating:false",
    ]);
  });

  it("confirm_renders_then_done_lists_clips", async () => {
    const { demo, events } = await boot("validate", { ...DATA, clips: ["out/01_a.mp4"] });
    const confirmed = demo.api.confirmSelection([1]);
    await vi.runAllTimersAsync();
    await confirmed;
    expect(kinds(events).slice(-2)).toEqual(["Editing", "Rendering"]);
    expect(last(events, "done")).toMatchObject({ ok: true, files: ["C:\\demo\\out\\01_a.mp4"] });
  });

  it("done_autoplays_to_the_done_screen", async () => {
    const { events } = await boot("done");
    expect(last(events, "done")).toMatchObject({ ok: true, files: ["clip 1"] });
  });

  it("done_error_ends_with_a_failed_done", async () => {
    const { events } = await boot("done-error");
    expect(last(events, "done").ok).toBe(false);
  });

  it("resume_scenario_rests_on_choosing", async () => {
    const { events } = await boot("resume", { ...DATA, clips: ["out/01_a.mp4"] });
    expect(kinds(events)).toEqual(["Preparing", "Choosing"]);
    expect(tail(phases(events)).busy).toBe(false);
    expect(last(events, "resume")).toEqual({ moments: 1, clips: 1 });
  });

  it("resume_clips_goes_to_review", async () => {
    const { demo, events } = await boot("resume", { ...DATA, clips: ["out/01_a.mp4"] });
    events.length = 0;
    const resumed = demo.api.resumeJob("clips");
    await vi.runAllTimersAsync();
    await resumed;
    expect(last(events, "clips")).toMatchObject({
      moments: 1,
      clips: [{ id: 1, file: "C:\\demo\\out\\01_a.mp4" }],
    });
    expect(tail(phases(events))).toEqual({ phase: { kind: "Reviewing" }, busy: false });
  });

  it("resume_moments_and_new_follow_the_real_flow", async () => {
    const { demo, events } = await boot("resume", { ...DATA, clips: ["out/01_a.mp4"] });
    events.length = 0;
    const m = demo.api.resumeJob("moments");
    await vi.runAllTimersAsync();
    await m;
    expect(kinds(events)).toEqual(["Preparing", "Validating"]);
    expect(last(events, "moments").moments).toHaveLength(1);
    events.length = 0;
    const n = demo.api.resumeJob("new");
    await vi.runAllTimersAsync();
    await n;
    expect(kinds(events)).toEqual(["Selecting", "Validating"]);
  });

  it("review_scenario_rests_on_reviewing_after_confirm", async () => {
    const { demo, events } = await boot("review", { ...DATA, clips: ["out/01_a.mp4"] });
    expect(tail(phases(events))).toEqual({ phase: { kind: "Reviewing" }, busy: false });
    expect(last(events, "clips").clips).toHaveLength(1);
    expect(events.map(([n]) => n)).not.toContain("done");
    void demo;
  });

  it("review_round_returns_to_reviewing", async () => {
    const { demo, events } = await boot("review", { ...DATA, clips: ["out/01_a.mp4"] });
    events.length = 0;
    const sent = demo.api.sendMessage("Clip changes: [1] start 3 s earlier.");
    await vi.runAllTimersAsync();
    await sent;
    expect(kinds(events)).toEqual(["Editing", "Rendering", "Reviewing"]);
    expect(last(events, "say")).toBe("Clip 1 now starts 3 s earlier.");
    expect(last(events, "clips").clips).toHaveLength(1);
    expect(tail(phases(events)).busy).toBe(false);
  });

  it("done_scenario_still_ends_on_done", async () => {
    const { events } = await boot("done", { ...DATA, clips: ["out/01_a.mp4"] });
    expect(events.map(([n]) => n)).not.toContain("clips");
  });

  it("cancel_goes_idle", async () => {
    const { demo, events } = await boot("validate");
    await demo.api.cancelJob();
    expect(tail(phases(events))).toEqual({ phase: { kind: "Idle" }, busy: false });
  });

  it("cancel_stops_a_sequence_still_playing", async () => {
    const { demo, events } = await start("vod");
    const job = demo.api.startJob("x.mp4", null, null, null, null);
    await vi.advanceTimersByTimeAsync(0);
    await demo.api.cancelJob();
    await vi.runAllTimersAsync();
    await job;
    expect(tail(phases(events))).toEqual({ phase: { kind: "Idle" }, busy: false });
    expect(events.map(([n]) => n)).not.toContain("moments");
  });

  it("cancel_during_render_stops_before_done", async () => {
    const { demo, events } = await boot("validate");
    const confirmed = demo.api.confirmSelection([1]);
    await vi.advanceTimersByTimeAsync(0);
    await demo.api.cancelJob();
    await vi.runAllTimersAsync();
    await confirmed;
    expect(tail(phases(events)).phase.kind).toBe("Idle");
    expect(events.map(([n]) => n)).not.toContain("done");
  });

  it.each(["done", "done-error", "validate"] as Scenario[])("zero_moments_end_like_the_real_app_%s", async (scenario) => {
    const { events } = await boot(scenario, { ...DATA, moments: [] });
    expect(last(events, "moments").moments).toEqual([]);
    expect(last(events, "done")).toMatchObject({ ok: true, files: [] });
    expect(last(events, "done").message).toContain("No moment");
    expect(tail(phases(events))).toEqual({ phase: { kind: "Done" }, busy: false });
  });

  it("unsubscribe_stops_the_handler", async () => {
    const demo = createDemo({ scenario: "vod", root: "C:\\demo", load: () => Promise.resolve(DATA), stepMs: 0 });
    const seen: unknown[] = [];
    const off = await demo.on("phase", (p) => seen.push(p));
    off();
    await demo.api.cancelJob();
    expect(seen).toEqual([]);
  });

  it("lang_is_kept_in_memory", async () => {
    const { demo } = await start("vod");
    expect(await demo.api.getLang()).toBeNull();
    await demo.api.setLang("en");
    expect(await demo.api.getLang()).toBe("en");
  });

  it("join_path_uses_the_root_separator", () => {
    expect(joinPath("C:\\demo", "out/a.mp4")).toBe("C:\\demo\\out\\a.mp4");
    expect(joinPath("/home/x/demo", "out/a.mp4")).toBe("/home/x/demo/out/a.mp4");
  });
});

describe("demo manual edits", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  async function reviewing() {
    const s = await boot("review");
    expect(s.events.some(([n]) => n === "clips")).toBe(true);
    const clip = s.events.find(([n]) => n === "clips")![1].clips[0];
    return { api: s.demo.api, clip };
  }
  const settle = async <T>(p: Promise<T>) => {
    await vi.runAllTimersAsync();
    return p;
  };

  it("demo_edit_trim_changes_duration_and_undo", async () => {
    const { api, clip } = await reviewing();
    const a = await settle(api.editClip(clip.id, { op: "trim", start: 0, end: 2 }));
    expect(a.duration).toBe(clip.duration + 2);
    expect(a.undo).toBe(1);
    const b = await settle(api.editClip(clip.id, { op: "trim", start: -1, end: 0 }));
    expect(b.duration).toBe(clip.duration + 3);
    expect(b.undo).toBe(2);
    const back = await settle(api.undoClip(clip.id));
    expect(back.duration).toBe(clip.duration + 2);
    expect(back.undo).toBe(1);
  });

  it("demo_trim_past_180_s_is_refused", async () => {
    const { api, clip } = await reviewing();
    const p = api.editClip(clip.id, { op: "trim", start: 0, end: 200 });
    const caught = p.catch((e) => e);
    await vi.runAllTimersAsync();
    expect(await caught).toBe("Demo: trim refused");
  });

  it("demo_undo_at_zero_rejects", async () => {
    const { api, clip } = await reviewing();
    const p = api.undoClip(clip.id).catch((e) => e);
    await vi.runAllTimersAsync();
    expect(await p).toMatch(/Demo/);
  });

  it("demo_clip_words_has_an_auto_cue", async () => {
    const { api, clip } = await reviewing();
    const { cues } = await settle(api.clipWords(clip.id));
    expect(cues.length).toBeGreaterThanOrEqual(10);
    expect(cues.some((c) => c.state === "auto")).toBe(true);
    expect(cues.some((c) => c.state === "fixed")).toBe(true);
  });
});
