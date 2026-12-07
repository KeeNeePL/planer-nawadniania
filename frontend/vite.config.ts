import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// `python -m planner_api --dev` runs the API on this port and Vite in front of it.
const apiPort = process.env.PLANNER_API_PORT ?? "8000";

export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": `http://127.0.0.1:${apiPort}` } },
  // One bundle of React, Leaflet and proj4, served from localhost.
  build: { chunkSizeWarningLimit: 1000 },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
    setupFiles: ["./src/testSetup.ts"],
  },
});
