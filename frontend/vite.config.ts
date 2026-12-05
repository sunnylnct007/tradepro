import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

// ONE BUILD ID, TWO PLACES (5 Dec 2026). The owner kept reading a desk tab
// opened before the last deploy: the options screen still showed a heading
// removed hours earlier, and "the screen is broken still" was a stale bundle.
// The id is baked into the bundle AND written to /version.json; the app polls
// the file and offers a reload when they differ (StaleBuildBanner).
const BUILD_ID = process.env.VITE_BUILD_ID || new Date().toISOString();

function versionFile(): Plugin {
  return {
    name: "tradepro-version-file",
    apply: "build",
    generateBundle() {
      this.emitFile({ type: "asset", fileName: "version.json",
                      source: JSON.stringify({ build: BUILD_ID }) });
    },
  };
}

export default defineConfig({
  plugins: [react(), versionFile()],
  define: { __BUILD_ID__: JSON.stringify(BUILD_ID) },
  // Allow ?raw imports from the repo root so the Help page can embed
  // docs/ARCHITECTURE.md without duplicating it inside frontend/.
  server: { port: 5173, fs: { allow: [".."] } },
  build: { outDir: "dist", sourcemap: true },
});
