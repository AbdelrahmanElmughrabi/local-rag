import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

// Dev: the UI runs on Vite (5173) and proxies /api to the backend.
// The backend's local-only guard accepts loopback Origins, so no rewrite is needed.
const BACKEND = "http://127.0.0.1:8765";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    proxy: { "/api": { target: BACKEND, changeOrigin: true } },
  },
  test: { environment: "node" },
});
