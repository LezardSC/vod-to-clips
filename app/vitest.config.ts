import { defineConfig } from "vitest/config";
import { fileURLToPath } from "node:url";

// fs.allow: the Preferences preview imports the subtitle fonts from ../factory/fonts, nothing else outside app/.
const fonts = fileURLToPath(new URL("../factory/fonts", import.meta.url));
export default defineConfig({ server: { fs: { allow: [".", fonts] } }, test: { include: ["src/**/*.test.ts"] } });
