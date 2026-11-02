import { convertFileSrc, invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { createDemo, joinPath, type DemoData } from "./demo/backend";
import { demoScenario } from "./demo/bar";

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
export type Clip = { id: number; file: string; title: string; description: string; duration: number };
export type Resume = { moments: number; clips: number };
export type Done = { ok: boolean; message: string; files: string[] };

export const realApi = {
  claudeStatus: () => invoke<ClaudeStatus>("claude_status"),
  openClaudeLogin: () => invoke<void>("open_claude_login"),
  runSetup: () => invoke<void>("run_setup"),
  startJob: (vod: string, twitch: string | null) => invoke<void>("start_job", { vod, twitch }),
  sendMessage: (text: string) => invoke<void>("send_message", { text }),
  confirmSelection: (ids: number[]) => invoke<void>("confirm_selection", { ids }),
  resumeJob: (start: "new" | "moments" | "clips") => invoke<void>("resume_job", { start }),
  cancelJob: () => invoke<void>("cancel_job"),
  getLang: () => invoke<string | null>("get_lang"),
  setLang: (lang: string) => invoke<void>("set_lang", { lang }),
  getPrefs: () => invoke<string | null>("get_prefs"),
  setPrefs: (json: string) => invoke<void>("set_prefs", { json }),
  openOutput: () => invoke<void>("open_output"),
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
