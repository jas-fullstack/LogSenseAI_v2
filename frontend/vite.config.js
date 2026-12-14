import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

// The dashboard calls /api/log-groups and /api/logs. In development Vite forwards
// /api/* to API_TARGET, so the browser only ever talks to localhost (no CORS needed).
//   API_TARGET=http://localhost:3000   -> scripts/local_api.py (default)
//   API_TARGET=https://<id>.execute-api.ap-southeast-2.amazonaws.com -> deployed API
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const target = env.API_TARGET || "http://localhost:3000";

  return {
    plugins: [react()],
    server: {
      port: 5173,
      proxy: {
        "/api": {
          target,
          changeOrigin: true,
          rewrite: (path) => path.replace(/^\/api/, ""),
        },
      },
    },
  };
});
