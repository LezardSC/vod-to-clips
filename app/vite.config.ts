import { defineConfig } from "vite";
// @ts-expect-error type error without @types/node package
import process from "node:process";
import { fileURLToPath } from "node:url";
const host = process.env.TAURI_DEV_HOST;
export const FS_ALLOW = ["../factory/fonts", "../dev/demo"].map((p) => fileURLToPath(new URL(p, import.meta.url)));

// https://vite.dev/config/
export default defineConfig(() => ({
  // Demo mode (`npm run demo`) reads the snapshot made by `factory demo-snapshot`.
  define: { __DEMO_ROOT__: JSON.stringify(fileURLToPath(new URL("../dev/demo", import.meta.url))) },

  // Vite options tailored for Tauri development and only applied in `tauri dev` or `tauri build`
  //
  // 1. prevent Vite from obscuring rust errors
  clearScreen: false,
  // 2. tauri expects a fixed port, fail if that port is not available
  server: {
    port: 1420,
    strictPort: true,
    host: host || false,
    hmr: host
      ? {
          protocol: "ws",
          host,
          port: 1421,
        }
      : undefined,
    // Only the app itself, the subtitle fonts the Preferences preview loads, and the demo snapshot: not the
    // whole repo (work/ holds the VOD caches).
    fs: { allow: [".", ...FS_ALLOW] },
    watch: {
      // 3. tell Vite to ignore watching `src-tauri`
      ignored: ["**/src-tauri/**"],
    },
  },
}));
