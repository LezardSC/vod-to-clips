// @vitest-environment happy-dom
import { describe, expect, it } from "vitest";
import { SCENARIOS } from "./backend";
import { demoScenario, mountBar } from "./bar";

describe("demo bar", () => {
  it("demo_scenario_reads_the_url_then_falls_back_to_vod", () => {
    expect(demoScenario("?demo=validate")).toBe("validate");
    expect(demoScenario("?demo=nope")).toBe("vod");
    expect(demoScenario("")).toBe("vod");
  });

  it("bar_has_one_button_per_scenario_and_disables_the_current_one", () => {
    const host = document.createElement("div");
    mountBar(host, "login");
    const buttons = [...host.querySelectorAll("button")];
    expect(buttons.map((b) => b.textContent)).toEqual(Object.values(SCENARIOS));
    expect(buttons.find((b) => b.textContent === SCENARIOS.login)!.disabled).toBe(true);
    expect(buttons.filter((b) => b.disabled)).toHaveLength(1);
  });
});
