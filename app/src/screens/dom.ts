/** DOM helpers shared by the screens. */

export function el<K extends keyof HTMLElementTagNameMap>(tag: K, className?: string, text?: string) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

/** A video player with only the controls the screens need (a click on the picture plays instead of hitting one). */
export function player(src: string): HTMLVideoElement {
  const video = el("video");
  video.controls = true;
  video.preload = "metadata";
  video.setAttribute("controlsList", "nofullscreen nodownload noplaybackrate noremoteplayback");
  video.disablePictureInPicture = true;
  // Every video with a source opens a media pipeline and an audio stream: a long list of them all
  // at once stutters on slower machines, so each one gets its source as it nears the screen.
  const observer = new IntersectionObserver(
    (entries) => {
      if (!entries.some((e) => e.isIntersecting)) return;
      observer.disconnect();
      load(video, src);
    },
    { rootMargin: "300px" },
  );
  observer.observe(video);
  return video;
}

function load(video: HTMLVideoElement, src: string): void {
  // WebKitGTK (Linux) hands media to GStreamer, which only reads http(s) and blob URLs: a file on
  // Tauri's `asset:` scheme there is fetched and played from memory. WebView2 gets http URLs.
  if (/^(https?|blob):/.test(src)) video.src = src;
  else
    fetch(src)
      .then((r) => r.blob())
      .then((blob) => (video.src = URL.createObjectURL(blob)))
      .catch(() => (video.src = src));
}

/** Frees the files: a video the WebView still holds open cannot be overwritten by the next render. */
export function releaseVideos(root: ParentNode): void {
  for (const video of root.querySelectorAll("video")) {
    video.pause();
    if (video.src.startsWith("blob:")) URL.revokeObjectURL(video.src);
    video.removeAttribute("src");
    video.load();
  }
}

/** What a failed backend call says, for the screen. */
export const errorMessage = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** `[<id>] <request>` per box, then `[note] <note>`: the round format the skill's GUI mode reads. */
export function roundParts(requests: { id: number; text: string }[], note: string): string {
  const parts = requests.map((r) => `[${r.id}] ${r.text}`);
  if (note) parts.push(`[note] ${note}`);
  return parts.join("; ");
}
