import { vi } from "vitest";

/** Replaces IntersectionObserver: `show(el)` scrolls `el` into view; `immediate` shows each element as soon as it is observed. */
export function stubObserver(immediate = false) {
  const watched = new Map<Element, IntersectionObserverCallback>();
  const show = (target: Element) => {
    const callback = watched.get(target);
    if (callback) callback([{ target, isIntersecting: true } as IntersectionObserverEntry], {} as IntersectionObserver);
  };
  class FakeObserver {
    constructor(private callback: IntersectionObserverCallback) {}
    observe(target: Element) {
      watched.set(target, this.callback);
      if (immediate) show(target);
    }
    unobserve(target: Element) {
      watched.delete(target);
    }
    disconnect() {
      for (const [target, callback] of watched) if (callback === this.callback) watched.delete(target);
    }
  }
  vi.stubGlobal("IntersectionObserver", FakeObserver);
  return { show, watching: (target: Element) => watched.has(target) };
}
