import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// On GitHub Actions the repo name comes from GITHUB_REPOSITORY (owner/repo), so a rename or transfer keeps working.
const repo = process.env.GITHUB_REPOSITORY?.split("/")[1] ?? "branchEye";
const base = process.env.GITHUB_PAGES === "true" ? `/${repo}/` : "/";

function rewritePublicPaths() {
  return {
    name: "rewrite-public-paths",
    transform(code, id) {
      if (base === "/" || !/\.[jt]sx?$/.test(id) || id.includes("node_modules")) return;
      if (!code.includes("/figma/") && !code.includes("/logo.svg")) return;
      return code.replace(/(["'`])\/((?:figma\/|logo\.svg))/g, `$1${base}$2`);
    },
  };
}

export default defineConfig({
  base,
  // GitHub Pages serves files only, so the demo there skips sign-in (src/auth/AuthGate.jsx).
  define: { __DEMO_WITHOUT_API__: process.env.GITHUB_PAGES === "true" },
  plugins: [react(), tailwindcss(), rewritePublicPaths()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    // The .NET API (backend/) in development. Same origin as the app, so auth cookies just work.
    proxy: {
      "/api": "http://localhost:5080",
      "/auth": "http://localhost:5080",
    },
  },
});
