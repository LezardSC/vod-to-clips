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
  // WebKitGTK (Linux) hands media to GStreamer, which only reads http(s) and blob URLs: a file on
  // Tauri's `asset:` scheme there is fetched and played from memory. WebView2 gets http URLs.
  if (/^(https?|blob):/.test(src)) video.src = src;
  else
    fetch(src)
      .then((r) => r.blob())
      .then((blob) => (video.src = URL.createObjectURL(blob)))
      .catch(() => (video.src = src));
  return video;
}

/** `[<id>] <request>` per box, then `[note] <note>`: the round format the skill's GUI mode reads. */
export function roundParts(requests: { id: number; text: string }[], note: string): string {
  const parts = requests.map((r) => `[${r.id}] ${r.text}`);
  if (note) parts.push(`[note] ${note}`);
  return parts.join("; ");
}
