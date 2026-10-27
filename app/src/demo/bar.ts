// Demo mode only: a bar to restart the app under another scenario.
import { SCENARIOS, type Scenario } from "./backend";

// Kept here rather than in styles.css so a release build carries none of it.
const STYLE = `.demo-bar { display: flex; flex-wrap: wrap; gap: 0.25rem; align-items: center; margin: -0.5rem -0.5rem 0.75rem;
  padding: 0.4rem; border: 2px dashed #b36b00; background: #fff4e0; font-size: 0.75rem; }
.demo-bar strong { color: #b36b00; margin-right: 0.25rem; }
.demo-bar button { font-size: 0.75rem; padding: 0.15rem 0.4rem; }`;

const known = (s: string | null | undefined): s is Scenario => !!s && s in SCENARIOS;

/** The `demo` URL parameter, else VITE_DEMO_SCREEN, else the VOD screen. */
export function demoScenario(search: string = location.search): Scenario {
  const fromUrl = new URLSearchParams(search).get("demo");
  if (known(fromUrl)) return fromUrl;
  const fromEnv = import.meta.env.VITE_DEMO_SCREEN as string | undefined;
  return known(fromEnv) ? fromEnv : "vod";
}

export function mountBar(host: HTMLElement, current: Scenario): void {
  const bar = document.createElement("nav");
  bar.className = "demo-bar";
  const tag = document.createElement("strong");
  tag.textContent = "DEMO";
  bar.append(tag);
  for (const [scenario, label] of Object.entries(SCENARIOS)) {
    const b = document.createElement("button");
    b.textContent = label;
    b.disabled = scenario === current;
    // A reload replays the whole startup (setup, Claude check) under the new scenario.
    b.onclick = () => (location.search = `?demo=${scenario}`);
    bar.append(b);
  }
  const style = document.createElement("style");
  style.textContent = STYLE;
  host.prepend(style, bar);
}
