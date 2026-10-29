// @vitest-environment happy-dom
import { afterEach, describe, expect, it, vi } from "vitest";
import { player } from "./dom";

afterEach(() => vi.unstubAllGlobals());

describe("player", () => {
  it("player_plays_http_sources_directly", () => {
    const fetch = vi.fn();
    vi.stubGlobal("fetch", fetch);
    const video = player("http://asset.localhost/C%3A%5Cclips%5C1.mp4?v=1");
    expect(video.src).toBe("http://asset.localhost/C%3A%5Cclips%5C1.mp4?v=1");
    expect(fetch).not.toHaveBeenCalled();
  });

  it("player_plays_custom_scheme_sources_from_memory", async () => {
    const blob = new Blob(["mp4"], { type: "video/mp4" });
    const fetch = vi.fn(() => Promise.resolve(new Response(blob)));
    vi.stubGlobal("fetch", fetch);
    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:preview");
    const video = player("asset://localhost/%2Fhome%2Fclips%2F1.mp4?v=1");
    expect(fetch).toHaveBeenCalledWith("asset://localhost/%2Fhome%2Fclips%2F1.mp4?v=1");
    await vi.waitFor(() => expect(video.getAttribute("src")).toBe("blob:preview"));
  });

  it("player_falls_back_to_the_source_when_the_fetch_fails", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new TypeError("unreachable"))));
    const video = player("asset://localhost/%2Fmissing.mp4");
    await vi.waitFor(() => expect(video.getAttribute("src")).toBe("asset://localhost/%2Fmissing.mp4"));
  });
});
