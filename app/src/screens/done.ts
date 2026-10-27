import { t } from "../i18n";
import { api, type Done } from "../api";

export function showDone(root: HTMLElement, done: Done, again: () => void): void {
  root.innerHTML = `<h2></h2><ul></ul><p><button id="open">${t("openFolder")}</button> <button id="again">${t("newVod")}</button></p>`;
  root.querySelector("h2")!.textContent = done.message;
  root.querySelector("ul")!.append(
    ...done.files.map((f) => Object.assign(document.createElement("li"), { textContent: f })),
  );
  root.querySelector<HTMLButtonElement>("#open")!.onclick = () => void api.openOutput();
  root.querySelector<HTMLButtonElement>("#again")!.onclick = again;
}
