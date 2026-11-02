import { defineConfig } from "vitest/config";

// fs.allow: the Preferences preview imports the subtitle fonts from ../factory/fonts.
export default defineConfig({ server: { fs: { allow: [".."] } }, test: { include: ["src/**/*.test.ts"] } });
