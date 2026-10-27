import { type Resume } from "../api";
import { t } from "../i18n";

export type Start = "new" | "moments" | "clips";

/** A VOD that already has a work dir: continue where it stopped, or start over. */
export function showResume(root: HTMLElement, r: Resume, pick: (start: Start) => void): void {
  root.innerHTML = `<h2>${t("resumeTitle")}</h2><p class="resume"></p>`;
  const choices: [Start, string][] = [];
  if (r.clips > 0) choices.push(["clips", t("resumeClips")]);
  choices.push(["moments", t("resumeMoments")], ["new", t("resumeNew")]);
  const row = root.querySelector(".resume")!;
  for (const [start, label] of choices) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = label;
    button.onclick = () => pick(start);
    row.append(button, " ");
  }
}
