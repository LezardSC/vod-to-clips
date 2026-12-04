import { convertFileSrc, invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { createDemo, joinPath, type DemoData } from "./demo/backend";
import { demoScenario } from "./demo/bar";
import type { Moment } from "./screens/validate";

export type Failure = { reason: "Login" | "Quota" | "Claude" | "Factory"; message: string; detail: string | null };
export type Phase =
  | { kind: "Idle" | "Preparing" | "Selecting" | "Validating" | "Editing" | "Rendering" | "Done" | "Choosing" | "Reviewing" }
  | { kind: "Failed"; data: Failure };
export type Step = "Select" | "Layouts" | "Validate" | "Edit" | "Subtitles";
export type ClaudeStatus =
  | { kind: "Missing" }
  | { kind: "NotLoggedIn" }
  | { kind: "Ready"; auth_method: string; subscription: string | null };
export type Quota = { five_hour: number; seven_day: number };
/** A published clip as the review screen shows it; `undo` counts the changes that can be undone. */
export type Clip = {
  id: number;
  file: string;
  title: string;
  description: string;
  hook: string;
  duration: number;
  undo: number;
};
/** One subtitle word of a clip as it is rendered (`factory subs --json`); `ats[0]` is its key for word edits. */
export type Cue = {
  ats: number[];
  text: string;
  whisper: string;
  state: "plain" | "fixed" | "censored" | "auto" | "dropped";
  streamer: boolean;
  /** Whose highlight the word gets: set by hand, else from the moment's speaker labels. */
  voice: "streamer" | "content";
};
export type WordAction =
  | "fix"
  | "censor"
  | "uncensor"
  | "drop"
  | "add_after"
  | "add_before"
  | "reset"
  | "set_streamer"
  | "set_content";
/** A manual edit of a clip (`factory edit`). */
export type ClipEdit =
  | { op: "trim"; start: number; end: number }
  | { op: "word"; at: number; action: WordAction; text?: string }
  /** Several word edits, applied in order: one render, one undo step. */
  | { op: "words"; edits: { op: "word"; at: number; action: WordAction; text?: string }[] }
  | { op: "text"; field: "hook" | "post_title" | "post_description"; text: string };
export type Resume = { moments: number; clips: number };
export type Done = { ok: boolean; message: string; files: string[] };

export const realApi = {
  claudeStatus: () => invoke<ClaudeStatus>("claude_status"),
  openClaudeLogin: () => invoke<void>("open_claude_login"),
  runSetup: () => invoke<void>("run_setup"),
  startJob: (vod: string, twitch: string | null, instructions: string | null, from: number | null, to: number | null) =>
    invoke<void>("start_job", { vod, twitch, instructions, from, to }),
  vodDuration: (vod: string) => invoke<number | null>("vod_duration", { vod }),
  sendMessage: (text: string) => invoke<void>("send_message", { text }),
  confirmSelection: (ids: number[]) => invoke<void>("confirm_selection", { ids }),
  resumeJob: (start: "new" | "moments" | "clips") => invoke<void>("resume_job", { start }),
  cancelJob: () => invoke<void>("cancel_job"),
  getLang: () => invoke<string | null>("get_lang"),
  setLang: (lang: string) => invoke<void>("set_lang", { lang }),
  getPrefs: () => invoke<string | null>("get_prefs"),
  setPrefs: (json: string) => invoke<void>("set_prefs", { json }),
  openOutput: () => invoke<void>("open_output"),
  clipWords: (id: number) =>
    invoke<string>("clip_words", { id }).then((json) => JSON.parse(json) as { cues: Cue[]; voices: boolean }),
  editClip: (id: number, edit: ClipEdit) =>
    invoke<string>("edit_clip", { id, edit: JSON.stringify(edit) }).then((json) => JSON.parse(json) as Clip),
  /** Moves a proposed moment's start and end (validation screen): its new data, preview and still. */
  trimMoment: (id: number, start: number, end: number) =>
    invoke<string>("trim_moment", { id, start, end }).then((json) => JSON.parse(json) as Moment),
  undoClip: (id: number) => invoke<string>("undo_clip", { id }).then((json) => JSON.parse(json) as Clip),
  finishReview: () => invoke<void>("finish_review"),
};

export const realOn = <T>(event: string, handler: (payload: T) => void) =>
  listen<T>(event, (e) => handler(e.payload));

/** `npm run demo`: the scripted backend replays dev/demo/ instead of the Rust side (never in a release build). */
export const DEMO = import.meta.env.VITE_DEMO === "1";

const demo = DEMO
  ? createDemo({
      scenario: demoScenario(),
      root: __DEMO_ROOT__,
      load: () =>
        fetch(convertFileSrc(joinPath(__DEMO_ROOT__, "demo.json"))).then((r) =>
          r.ok ? (r.json() as Promise<DemoData>) : Promise.reject(r.status),
        ),
      stepMs: 400,
    })
  : null;

export const api = demo ? demo.api : realApi;
export const on = demo ? demo.on : realOn;
