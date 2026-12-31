// Component tests run in a fake DOM (jsdom), where most React Testing Library tests run (docs/typescript-design.md, D14).
import { defineConfig } from "vitest/config";

export default defineConfig({
  esbuild: { jsx: "automatic" },
  test: { environment: "jsdom" },
});
