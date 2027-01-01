import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    environment: "jsdom",
    include: ["tests/frontend/**/*.test.js"],
    testTimeout: 10000,
    hookTimeout: 10000,
  },
});
