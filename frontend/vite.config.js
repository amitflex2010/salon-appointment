import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development the services are reached through these proxies, as nginx does in Docker.
const agent = process.env.AGENT_URL || "http://localhost:8002";
const api = process.env.BOOKING_API_URL || "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  build: { rollupOptions: { input: ["index.html", "admin.html"] } },
  // The patterns are anchored so /admin.html is served by Vite, not proxied.
  server: { port: 3000, proxy: { "/web": agent, "^/account/": api, "^/admin/": api, "^/platform/": api, "^/salons$": api } },
  test: { environment: "jsdom" },
});
