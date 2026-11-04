import { DEMO, api, on, type Clip, type Done, type Failure, type Phase, type Quota, type Resume } from "./api";
import { showDone } from "./screens/done";
import { openPrefs } from "./screens/prefs";
import { showProgress, type ProgressView } from "./screens/progress";
import { showResume } from "./screens/resume";
import { showReview, type ReviewView } from "./screens/review";
import { claudeReady, quotaLine, runSetup } from "./screens/setup";
import { showValidate, type Moment, type ValidateView } from "./screens/validate";
import { showVod } from "./screens/vod";
import { type Lang, onLangChange, setLang, startupLang, t } from "./i18n";

type Screen = "vod" | "progress" | "validate" | "done" | "setup" | "resume" | "review";

const screen = document.querySelector<HTMLElement>("#screen")!;
const quota = document.querySelector<HTMLElement>("#quota")!;
const langSelect = document.querySelector<HTMLSelectElement>("#lang")!;
const banner = document.querySelector<HTMLElement>("#banner")!;
const prefsButton = document.querySelector<HTMLButtonElement>("#prefs")!;

let current: Screen | null = null;
let progress: ProgressView | null = null;
let validate: ValidateView | null = null;
let review: ReviewView | null = null;
let lastMoments: Moment[] = [];
let lastClips: Clip[] = [];
let lastResume: Resume = { moments: 0, clips: 0 };
let lastDone: Done | null = null;
/** Everything Claude said since the job started, replayed when the validation screen opens. */
let transcript: string[] = [];

function fail(failure: Failure | string) {
  const f = typeof failure === "string" ? { message: failure, detail: null } : failure;
  banner.replaceChildren(f.message);
  banner.hidden = false;
  if (f.detail) {
    const details = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = t("details");
    const pre = document.createElement("pre");
    pre.textContent = f.detail;
    details.append(summary, pre);
    banner.append(details);
  }
}

function renderResume() {
  showResume(screen, lastResume, (start) => void api.resumeJob(start).catch(fail));
}

function showResult(done: Done) {
  current = "done";
  lastDone = done;
  syncLanguageControl();
  renderDone(done);
  if (!done.ok) fail(done.message);
}

function renderDone(done: Done) {
  showDone(screen, done, () => {
    current = null;
    go("vod");
  });
}

/** The screens are drawn once in the language of the moment, so it can only change between jobs. */
function syncLanguageControl() {
  langSelect.disabled = current !== "vod" && current !== "done";
}

function applyLanguage(lang: Lang) {
  document.querySelector("#title")!.textContent = t("appTitle");
  document.querySelector("#lang-label")!.textContent = `${t("language")} `;
  prefsButton.textContent = t("prefs");
  langSelect.value = lang;
  if (current === "vod") {
    current = null;
    go("vod");
  } else if (current === "done" && lastDone) renderDone(lastDone);
}

function go(next: Screen) {
  if (current === next) return;
  current = next;
  syncLanguageControl();
  banner.hidden = true;
  if (next === "vod") showVod(screen, fail);
  else if (next === "progress") progress = showProgress(screen);
  else if (next === "validate") {
    validate = showValidate(screen, {
      confirm: (ids) => {
        // Editing takes minutes before any render: leave the validation screen right away and say so.
        go("progress");
        progress?.setStep("Edit");
        progress?.note(t("editingStarted"));
        void api.confirmSelection(ids).catch((e) => {
          go("validate");
          fail(e);
        });
      },
      send: (text) => void api.sendMessage(text).catch(fail),
      cancel: () => void api.cancelJob(),
    });
    for (const said of transcript) validate.say(said);
    validate.setMoments(lastMoments);
  } else if (next === "resume") renderResume();
  else if (next === "review") {
    review = showReview(screen, lastClips, {
      send: (text) =>
        api.sendMessage(text).catch((e) => {
          fail(e);
          throw e;
        }),
      // The screen ran `api.finishReview` first; manual edits may have renamed files since the last `clips` event.
      finish: (clips) => {
        lastClips = clips;
        showResult({ ok: true, message: t("clipsReady"), files: clips.map((c) => c.file) });
      },
      fail,
      cancel: () => void api.cancelJob(),
    });
  }
}

const STEP_OF_PHASE: Partial<Record<Phase["kind"], string>> = {
  Preparing: "Prepare",
  Selecting: "Select",
  Rendering: "Render",
};

function onPhase({ phase, busy }: { phase: Phase; busy: boolean }) {
  switch (phase.kind) {
    case "Idle":
      go("vod");
      break;
    case "Validating":
      go("validate");
      validate?.setBusy(busy);
      break;
    case "Choosing":
      go("resume");
      break;
    case "Reviewing":
      go("review");
      review?.setBusy(busy);
      break;
    case "Done":
      break; // the `done` event shows the result
    case "Failed":
      go("vod");
      fail(phase.data);
      if (phase.data.reason === "Login") {
        // The login flow only ran at startup: run it again instead of asking to restart the app.
        void claudeReady(screen).then(() => {
          current = null;
          go("vod");
        });
      }
      break;
    default:
      // A review round (Editing, Rendering) keeps the review screen, busy.
      if (current === "review") {
        review?.setBusy(busy);
        break;
      }
      // After the user's chat message the pipeline goes back to Selecting/Editing: stay on the validation screen.
      if (current === "validate" && phase.kind !== "Rendering") {
        validate?.setBusy(busy);
        break;
      }
      go("progress");
      if (STEP_OF_PHASE[phase.kind]) progress?.setStep(STEP_OF_PHASE[phase.kind]!);
      if (phase.kind === "Preparing") transcript = [];
      // Claude asked something, or found nothing: let the user answer or go back.
      if (!busy) {
        progress?.rest({
          send: (text) => void api.sendMessage(text).catch(fail),
          back: () => {
            current = null;
            go("vod");
          },
        });
      }
  }
}

window.addEventListener("DOMContentLoaded", async () => {
  if (DEMO) void import("./demo/bar").then((m) => m.mountBar(document.body, m.demoScenario()));
  await on<{ phase: Phase; busy: boolean }>("phase", onPhase);
  await on<string>("step", (step) => progress?.setStep(step));
  await on<string>("say", (text) => {
    transcript.push(text);
    if (current === "validate") validate?.say(text);
    else if (current === "review") review?.say(text);
    else progress?.say(text);
  });
  await on<string>("progress", (line) => progress?.line(line));
  await on<string>("warning", fail);
  await on<Quota>("quota", (q) => (quota.textContent = quotaLine(q)));
  await on<{ moments: Moment[] }>("moments", (payload) => {
    lastMoments = payload.moments;
    validate?.setMoments(lastMoments);
  });
  await on<Resume>("resume", (r) => {
    lastResume = r;
    if (current === "resume") renderResume();
  });
  await on<{ moments: number; clips: Clip[] }>("clips", (payload) => {
    lastClips = payload.clips;
    if (current === "review") review?.setClips(lastClips);
  });
  await on<Done>("done", showResult);

  onLangChange(applyLanguage);
  const stored = await api.getLang().catch(() => null);
  const startup = startupLang(stored, navigator.language);
  setLang(startup.lang);
  if (startup.save) void api.setLang(startup.lang);
  // Opens over any screen: preferences only matter to the next VOD whose editing starts.
  prefsButton.onclick = () => void openPrefs().catch(fail);
  langSelect.onchange = () => {
    const lang = langSelect.value === "fr" ? "fr" : "en";
    setLang(lang);
    void api.setLang(lang);
  };

  current = "setup";
  syncLanguageControl();
  await runSetup(screen);
  go("vod");
});
