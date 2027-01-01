import { defineConfig, type ProxyOptions } from "vite";
import react from "@vitejs/plugin-react";

/**
 * The dev server proxies /api and /health to the backend and attaches the
 * operator token itself.
 *
 * This is deliberate: the token never reaches the browser, so it cannot be
 * read out of localStorage by an XSS in any dependency, and it never appears
 * in a request the browser could be tricked into replaying cross-origin. The
 * browser talks to one same-origin server that happens to forward.
 *
 * In production the same contract holds — a reverse proxy in front of the
 * built assets performs the authentication. The UI code is identical either
 * way because it only ever calls same-origin paths.
 */
const apiTarget = process.env.API_TARGET ?? "http://api:8000";
const apiToken = process.env.API_TOKEN ?? "";

// When a login is configured, the browser authenticates with its own session
// cookie and the proxy must NOT inject the token — otherwise every request
// would be authenticated regardless of whether anyone logged in, and the login
// screen would protect nothing. With no login configured, the proxy injects
// the token as before (fine behind a private network). The cookie is forwarded
// either way by http-proxy's defaults.
const loginEnabled = Boolean(process.env.OPERATOR_PASSWORD);

function authenticatedProxy(): ProxyOptions {
  return {
    target: apiTarget,
    changeOrigin: true,
    configure: (proxy) => {
      proxy.on("proxyReq", (proxyReq) => {
        if (apiToken && !loginEnabled) {
          proxyReq.setHeader("Authorization", `Bearer ${apiToken}`);
        }
      });
    },
  };
}

export default defineConfig({
  plugins: [react()],
  server: {
    host: "0.0.0.0",
    port: 5173,
    // No other website may show this one inside a frame and steal clicks.
    headers: {
      "X-Frame-Options": "DENY",
      "X-Content-Type-Options": "nosniff",
      "Referrer-Policy": "no-referrer",
    },
    proxy: {
      "/api": authenticatedProxy(),
      "/health": authenticatedProxy(),
    },
  },
  build: { outDir: "dist", sourcemap: true },
});
