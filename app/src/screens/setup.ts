import { dictionaries, type Key, t } from "../i18n";
import { api, on, type ClaudeStatus, type Quota } from "../api";

export const stepLabel = (step: string): string => {
  const key = `step${step}` as Key;
  return key in dictionaries.fr ? t(key) : step;
};

export function quotaLine(q: Quota): string {
  return t("quota", { five: Math.round(q.five_hour * 100), seven: Math.round(q.seven_day * 100) });
}

/** First launch: installs the tools, then checks Claude Code. Resolves once everything is ready. */
export async function runSetup(root: HTMLElement): Promise<void> {
  root.innerHTML = `<h2>${t("setupTitle")}</h2><p class="note"></p><progress max="1" value="0"></progress>
    <p class="step"></p><div class="claude"></div><div class="error"></div>`;
  root.querySelector(".note")!.textContent = t("quotaNote");
  const bar = root.querySelector("progress")!;
  const step = root.querySelector(".step")!;
  const error = root.querySelector(".error")!;
  const claude = root.querySelector<HTMLElement>(".claude")!;

  const off = await on<{ step: string; fraction: number }>("setup_progress", (p) => {
    step.textContent = stepLabel(p.step);
    step.classList.add("waiting");
    bar.value = p.fraction;
  });
  try {
    for (;;) {
      try {
        await api.runSetup();
        break;
      } catch (e) {
        // The first line is French; what follows is a tool's raw (English) output.
        const [message, ...detail] = String(e).split("\n");
        step.classList.remove("waiting");
        error.replaceChildren(message);
        if (detail.length) {
          const details = document.createElement("details");
          const summary = document.createElement("summary");
          summary.textContent = t("details");
          const pre = document.createElement("pre");
          pre.textContent = detail.join("\n");
          details.append(summary, pre);
          error.append(details);
        }
        await button(claude, t("retry"));
        error.textContent = "";
      }
    }
  } finally {
    off();
  }
  step.textContent = "";
  step.classList.remove("waiting");
  bar.hidden = true;
  await claudeReady(claude);
}

function button(host: HTMLElement, label: string): Promise<void> {
  return new Promise((resolve) => {
    const b = document.createElement("button");
    b.textContent = label;
    b.onclick = () => resolve();
    host.replaceChildren(b);
  });
}

export async function claudeReady(host: HTMLElement): Promise<void> {
  for (;;) {
    const status: ClaudeStatus = await api.claudeStatus();
    if (status.kind === "Ready") return;
    const text = document.createElement("p");
    if (status.kind === "Missing") {
      text.innerHTML =
        t("claudeMissing");
      host.replaceChildren(text);
      await button(host, t("claudeInstalled"));
    } else {
      text.textContent = t("claudeLoggedOut");
      host.replaceChildren(text);
      const login = document.createElement("button");
      login.textContent = t("login");
      login.onclick = () => void api.openClaudeLogin().catch((e) => (text.textContent = String(e)));
      host.append(login);
      await button(host.appendChild(document.createElement("div")), t("loginDone"));
    }
  }
}
