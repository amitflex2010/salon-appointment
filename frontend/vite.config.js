import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development the agent is reached through this proxy, as nginx does in Docker.
const agent = process.env.AGENT_URL || "http://localhost:8002";

export default defineConfig({
  plugins: [react()],
  server: { port: 3000, proxy: { "/web": agent } },
  test: { environment: "jsdom" },
});
