import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "VITE_");
  const target = env.VITE_PROXY_TARGET || "http://127.0.0.1:8000";

  // Read from the backend's .env and used only here, so it never reaches the browser.
  const adminKey = loadEnv(mode, "..", "TOMATO_ADMIN_KEY").TOMATO_ADMIN_KEY;

  // The backend sends no CORS headers, so the browser talks to Vite and Vite talks to the API.
  const forward = {
    target,
    changeOrigin: true,
    configure(proxy) {
      proxy.on("proxyReq", (proxyReq, req) => {
        // Only this app, open on this computer, may act as admin. Other sites and other machines may not.
        const local = ["127.0.0.1", "::1", "::ffff:127.0.0.1"].includes(req.socket.remoteAddress);
        const fromApp = req.headers["sec-fetch-site"] === "same-origin";
        if (adminKey && local && fromApp && req.url.startsWith("/api/admin/")) proxyReq.setHeader("X-Admin-Key", adminKey);
      });
      proxy.on("error", (_error, _req, res) => {
        if (res.headersSent === false) {
          res.writeHead(502, { "Content-Type": "application/json" });
          res.end(JSON.stringify({ detail: { error: "backend_unreachable", message: `The API at ${target} is not responding. Start the backend and try again.` } }));
        }
      });
    },
  };
  const proxy = { "/api": forward, "/chat": forward, "/health": forward };

  return { plugins: [react()], server: { proxy }, preview: { proxy } };
});
