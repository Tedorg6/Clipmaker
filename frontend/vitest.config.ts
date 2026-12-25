import { defineConfig } from "vitest/config";

// Unit tests for the interface (design tokens, wheel physics, timeline math...). Browser flows are in e2e/.
export default defineConfig({
  test: { include: ["src/**/*.test.ts"], environment: "node", css: true },
});
