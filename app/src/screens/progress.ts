import { t } from "../i18n";
import { api, type Step } from "../api";

const STEPS = ["Prepare", "Select", "Layouts", "Validate", "Edit", "Subtitles", "Render"] as const;

export type ProgressView = {
  setStep(step: string): void;
  say(text: string): void;
  /** A lasting line above Claude's messages, which replace each other. */
  note(text: string): void;
  line(text: string): void;
  /** The pipeline is waiting for the user (Claude asked something, or found nothing): reply or go back. */
  rest(actions: { send(text: string): void; back(): void }): void;
};

export function showProgress(root: HTMLElement): ProgressView {
  root.innerHTML = `<h2>${t("progressTitle")}</h2><ol class="steps"></ol>
    <p class="notice running" hidden></p><p class="say"></p><p class="line"></p><button id="cancel">${t("cancel")}</button>`;
  const list = root.querySelector("ol")!;
  for (const key of STEPS) {
    const li = document.createElement("li");
    li.dataset.step = key;
    li.textContent = t(`step${key}`);
    list.append(li);
  }
  root.querySelector<HTMLButtonElement>("#cancel")!.onclick = () => void api.cancelJob();
  return {
    setStep(step: Step | string) {
      let reached = true;
      for (const li of list.children as HTMLCollectionOf<HTMLElement>) {
        li.className = reached ? (li.dataset.step === step ? "current waiting" : "past") : "";
        if (li.dataset.step === step) reached = false;
      }
    },
    say: (t) => (root.querySelector(".say")!.textContent = t),
    note(text) {
      const note = root.querySelector<HTMLElement>(".running")!;
      note.textContent = text;
      note.hidden = false;
    },
    line: (t) => (root.querySelector(".line")!.textContent = t),
    rest({ send, back }) {
      root.querySelector<HTMLButtonElement>("#cancel")!.hidden = true;
      // Nothing runs while the streamer answers: no spinner.
      root.querySelector(".waiting")?.classList.remove("waiting");
      const form = document.createElement("form");
      const input = document.createElement("input");
      input.placeholder = t("replyPlaceholder");
      input.autocomplete = "off";
      const reply = document.createElement("button");
      reply.textContent = t("send");
      form.append(input, reply);
      form.onsubmit = (e) => {
        e.preventDefault();
        const text = input.value.trim();
        if (!text) return;
        form.remove();
        back_.remove();
        send(text);
      };
      const back_ = document.createElement("button");
      back_.id = "back";
      back_.textContent = t("back");
      back_.onclick = back;
      root.append(form, back_);
    },
  };
}
