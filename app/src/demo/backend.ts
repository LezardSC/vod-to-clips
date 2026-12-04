// Demo mode only: stands in for the Rust side, replaying a snapshot of one run (dev/demo/) under a scenario.
import type { Clip, ClaudeStatus, ClipEdit, Cue, Done, Failure, Phase, realApi, realOn } from "../api";
import { t } from "../i18n";
import type { Moment } from "../screens/validate";

export type Scenario =
  | "setup" | "setup-error" | "claude-missing" | "login"
  | "vod" | "progress" | "validate" | "resume" | "review" | "done" | "done-error"
  | "failed-login" | "failed-quota" | "failed-claude" | "failed-factory";

/** Dev bar labels, in bar order. */
export const SCENARIOS: Record<Scenario, string> = {
  setup: "Setup",
  "setup-error": "Setup error",
  "claude-missing": "No Claude",
  login: "Login",
  vod: "VOD",
  progress: "Progress",
  validate: "Validation",
  resume: "Resume",
  review: "Clip review",
  done: "Done",
  "done-error": "Done (failed)",
  "failed-login": "Failed: login",
  "failed-quota": "Failed: quota",
  "failed-claude": "Failed: Claude",
  "failed-factory": "Failed: factory",
};

const MAX_CLIP_SECONDS = 180;
/** Fixed subtitle words of the demo clip card: invented, one auto-corrected, one fixed by hand. */
const DEMO_WORDS = ["No", "way", "this", "actually", "worked", "on", "the", "first", "try", "that", "was", "unreal"];
const DEMO_CUES: Cue[] = DEMO_WORDS.map((text, i) => ({
  ats: [i * 0.4],
  text,
  whisper: text,
  state: "plain",
  streamer: true,
  voice: "streamer",
}));
DEMO_CUES[4] = { ...DEMO_CUES[4], text: "worked", whisper: "worked", state: "auto" };
DEMO_CUES[9] = { ...DEMO_CUES[9], text: "that", whisper: "vat", state: "fixed" };

/** demo.json: file paths are relative to the snapshot folder. */
export type DemoData = { offset: number | null; moments: Moment[]; clips: string[] };
export type DemoApi = typeof realApi;
export type DemoOn = typeof realOn;

type Handler = (payload: any) => void;
type Emit = [event: string, payload: unknown];

const FAILURES: Record<string, Failure> = {
  "failed-login": { reason: "Login", message: "Claude Code is no longer logged in.", detail: null },
  "failed-quota": {
    reason: "Quota",
    message: "Claude usage limit reached: try again later, the VOD will resume where it stopped.",
    detail: "Claude AI usage limit reached|1761500000",
  },
  "failed-claude": { reason: "Claude", message: "Claude Code stopped midway.", detail: "exit code 1\nAPI Error: 529 Overloaded" },
  "failed-factory": {
    reason: "Factory",
    message: "Preparing the VOD failed.",
    detail: "Traceback (most recent call last):\n  File \"factory/prepare.py\", line 42\nFfmpegError: invalid data",
  },
};

const NO_SNAPSHOT = "No demo snapshot: run `uv run python -m factory demo-snapshot <vod>` first.";
const READY: ClaudeStatus = { kind: "Ready", auth_method: "claude.ai", subscription: "pro" };
/** Scenarios that play a job on their own once the app reaches the VOD screen. */
const AUTOPLAY: Scenario[] = [
  "progress", "validate", "resume", "review", "done", "done-error", "failed-login", "failed-quota", "failed-claude", "failed-factory",
];

export function joinPath(root: string, rel: string): string {
  const sep = root.includes("\\") ? "\\" : "/";
  return `${root.replace(/[\\/]+$/, "")}${sep}${rel.split("/").join(sep)}`;
}

export function createDemo(opts: {
  scenario: Scenario;
  root: string;
  load: () => Promise<DemoData>;
  stepMs: number;
}): { api: DemoApi; on: DemoOn } {
  const { scenario, root, stepMs } = opts;
  const handlers = new Map<string, Set<Handler>>();
  let phase: Phase = { kind: "Idle" };
  let statusCalls = 0;
  let setupCalls = 0;
  let ready = false;
  /** The next Claude check says "not logged in" once: the login scenario, or after a Login failure. */
  let loggedOut = scenario === "login";
  let lang: string | null = null;
  // Preferences stay in memory: the demo never writes the real config dir.
  let prefs: string | null = null;
  let data: DemoData | null = null;
  /** Bumped by cancelJob: a sequence started before it stops emitting. */
  let generation = 0;
  /** The clips of the last review round, edited in place so repeated edits and undos stay consistent. */
  const clipState = new Map<number, Clip>();
  const history = new Map<number, Clip[]>();

  const emit = (event: string, payload: unknown) => {
    if (event === "phase") phase = (payload as { phase: Phase }).phase;
    for (const h of handlers.get(event) ?? []) h(payload);
  };
  const pause = () => new Promise<void>((resolve) => setTimeout(resolve, stepMs));
  const play = async (steps: Emit[], run = generation) => {
    for (const [event, payload] of steps) {
      await pause();
      if (run !== generation) return;
      emit(event, payload);
    }
  };
  const busy = (kind: Phase["kind"], b = true): Emit => ["phase", { phase: { kind }, busy: b }];
  const rooted = (rel: string | null) => (rel ? joinPath(root, rel) : null);

  async function loaded(): Promise<DemoData | null> {
    if (!data) data = await opts.load().catch(() => null);
    return data;
  }

  const momentsEvent = (d: DemoData): Emit => [
    "moments",
    { moments: d.moments.map((m) => ({ ...m, preview: rooted(m.preview), still: rooted(m.still), debug: rooted(m.debug) })) },
  ];

  async function job(): Promise<void> {
    const run = generation;
    await play([busy("Preparing")], run);
    const failure = FAILURES[scenario];
    if (failure) {
      // main.ts runs the Claude check again after a Login failure: show it the login screen.
      if (failure.reason === "Login") loggedOut = true;
      return play([["phase", { phase: { kind: "Failed", data: failure }, busy: false }]], run);
    }
    const d = await loaded();
    if (!d) {
      const data: Failure = { reason: "Factory", message: NO_SNAPSHOT, detail: null };
      return play([["phase", { phase: { kind: "Failed", data }, busy: false }]], run);
    }
    if (scenario === "resume") {
      return play([["resume", { moments: d.moments.length, clips: d.clips.length }], busy("Choosing", false)], run);
    }
    await play([
      ["progress", "Transcribing the audio…"],
      busy("Selecting"),
      ["step", "Select"],
      ["say", "Reading the timeline and looking for the best moments."],
    ], run);
    if (scenario === "progress") return;
    // Like the real app: zero moments ends the job with the "no moment" sentence.
    const end: Emit[] = d.moments.length
      ? [busy("Validating", false)]
      : [["done", { ok: true, message: t("noMoments"), files: [] }], busy("Done", false)];
    await play([["step", "Layouts"], momentsEvent(d), ...end], run);
  }

  /** Clip objects for the review screen, built from the demo's rendered files. */
  function clipsEvent(d: DemoData | null, ids: number[]): Emit {
    const files = d?.clips.length ? d.clips : ids.map((i) => `clip ${i}`);
    const clips: Clip[] = files.map((f, i) => {
      const name = f.split(/[\\/]/).pop() ?? f;
      const m = /^(\d+)_(.*?)(\.\w+)?$/.exec(name);
      const id = m ? Number(m[1]) : i + 1;
      const moment = d?.moments.find((x) => x.id === id);
      return {
        id,
        file: d?.clips.length ? joinPath(root, f) : f,
        title: moment?.hook ?? (m ? m[2].replace(/[_-]+/g, " ") : name),
        description: moment?.summary ?? "",
        hook: "",
        duration: moment ? Math.max(1, Math.round(moment.end - moment.start)) : 30,
        undo: 0,
      };
    });
    clipState.clear();
    history.clear();
    for (const c of clips) clipState.set(c.id, c);
    return ["clips", { moments: d?.moments.length ?? 0, clips }];
  }

  async function reviewRound(): Promise<void> {
    const run = generation;
    await play([
      busy("Editing"),
      ["say", "Editing the clips."],
      busy("Rendering"),
      ["say", "Clip 1 now starts 3 s earlier."],
      clipsEvent(data, []),
      busy("Reviewing", false),
    ], run);
  }

  async function resume(start: "new" | "moments" | "clips"): Promise<void> {
    const run = generation;
    const d = await loaded();
    if (!d) return;
    if (start === "clips") {
      return play([clipsEvent(d, []), busy("Reviewing", false)], run);
    }
    if (start === "moments") {
      return play([busy("Preparing"), momentsEvent(d), busy("Validating", false)], run);
    }
    await play([busy("Selecting"), ["step", "Select"], ["step", "Layouts"], momentsEvent(d), busy("Validating", false)], run);
  }

  async function confirm(ids: number[]): Promise<void> {
    const run = generation;
    await play([
      busy("Editing"),
      ["step", "Edit"],
      ["say", "Editing the clips."],
      ["step", "Subtitles"],
      busy("Rendering"),
      ["progress", "clip 1: rendering…"],
    ], run);
    const clips = data?.clips ?? [];
    const done: Done =
      scenario === "done-error"
        ? { ok: false, message: "Rendering clip 1 failed.", files: [] }
        : {
            ok: true,
            message: `${ids.length} clip(s) ready`,
            files: clips.length ? clips.map((c) => joinPath(root, c)) : ids.map((i) => `clip ${i}`),
          };
    if (scenario === "review" && done.ok) {
      return play([clipsEvent(data, ids), busy("Reviewing", false)], run);
    }
    await play([["done", done]], run);
  }

  async function autoplay(): Promise<void> {
    await job();
    const first = data?.moments[0];
    if ((scenario === "done" || scenario === "done-error" || scenario === "review") && phase.kind === "Validating" && first) {
      await confirm([first.id]);
    }
  }

  const api: DemoApi = {
    claudeStatus: async () => {
      statusCalls += 1;
      if (statusCalls === 1 && scenario === "claude-missing") return { kind: "Missing" };
      if (loggedOut) {
        loggedOut = false;
        return { kind: "NotLoggedIn" };
      }
      if (!ready) {
        ready = true;
        emit("quota", { five_hour: 0.32, seven_day: 0.11 });
        if (AUTOPLAY.includes(scenario)) setTimeout(() => void autoplay(), stepMs);
      }
      return READY;
    },
    openClaudeLogin: async () => {},
    runSetup: async () => {
      setupCalls += 1;
      if (scenario === "setup") {
        await play([
          ["setup_progress", { step: "DownloadFfmpeg", fraction: 0.3 }],
          ["setup_progress", { step: "SyncPython", fraction: 0.6 }],
        ]);
        return new Promise<void>(() => {}); // the install screen stays
      }
      if (scenario === "setup-error" && setupCalls === 1) {
        await play([["setup_progress", { step: "DownloadFfmpeg", fraction: 0.3 }]]);
        throw "Downloading the tools failed.\ncurl: (6) Could not resolve host: github.com";
      }
      await play([["setup_progress", { step: "SyncPython", fraction: 1 }]]);
    },
    startJob: () => job(),
    vodDuration: async () => 5 * 3600 + 42 * 60 + 10,
    sendMessage: async (text) => {
      if (phase.kind === "Reviewing" && text.startsWith("Clip changes:")) return reviewRound();
      const reply: Emit = ["say", "OK, I adjusted the moments."];
      if (phase.kind === "Validating" && data) {
        return play([busy("Validating"), reply, momentsEvent(data), busy("Validating", false)]);
      }
      await play([reply, busy(phase.kind, false)]);
    },
    confirmSelection: (ids) => confirm(ids),
    resumeJob: (start) => resume(start),
    cancelJob: async () => {
      generation += 1;
      emit("phase", { phase: { kind: "Idle" }, busy: false });
    },
    getPrefs: async () => prefs,
    setPrefs: async (json) => {
      prefs = json;
    },
    getLang: async () => lang,
    setLang: async (l) => {
      lang = l;
    },
    openOutput: async () => {},
    clipWords: async () => {
      await pause();
      return { voices: true, cues: DEMO_CUES.map((c) => ({ ...c, ats: [...c.ats] })) };
    },
    editClip: async (id, edit: ClipEdit) => {
      await pause();
      const clip = clipState.get(id);
      if (!clip) throw `Demo: unknown clip ${id}`;
      let next: Clip = { ...clip, undo: clip.undo + 1 };
      if (edit.op === "trim") {
        const duration = clip.duration - edit.start + edit.end;
        if (duration > MAX_CLIP_SECONDS) throw "Demo: trim refused";
        next.duration = Math.max(1, duration);
      } else if (edit.op === "text") {
        const field = { hook: "hook", post_title: "title", post_description: "description" }[edit.field] as "hook" | "title" | "description";
        next = { ...next, [field]: edit.text };
      }
      history.set(id, [...(history.get(id) ?? []), clip]);
      clipState.set(id, next);
      return next;
    },
    trimMoment: async (id, deltaStart, deltaEnd) => {
      await pause();
      const m = (await loaded())?.moments.find((x) => x.id === id);
      if (!m) throw `Demo: unknown moment ${id}`;
      const start = m.start + deltaStart;
      const end = m.end + deltaEnd;
      if (end - start < 0.5) throw "Demo: trim refused";
      if (end - start > MAX_CLIP_SECONDS) throw "Demo: trim refused";
      Object.assign(m, { start, end });
      return { ...m, preview: rooted(m.preview)!, still: rooted(m.still), debug: rooted(m.debug) };
    },
    undoClip: async (id) => {
      await pause();
      const clip = clipState.get(id);
      const previous = history.get(id)?.pop();
      if (!clip || !previous || clip.undo <= 0) throw "Demo: nothing to undo";
      const back = { ...previous, undo: clip.undo - 1 };
      clipState.set(id, back);
      return back;
    },
    finishReview: async () => {},
  };

  const on = (async <T>(event: string, handler: (payload: T) => void) => {
    if (!handlers.has(event)) handlers.set(event, new Set());
    handlers.get(event)!.add(handler);
    return () => void handlers.get(event)!.delete(handler);
  }) as DemoOn;

  return { api, on };
}
