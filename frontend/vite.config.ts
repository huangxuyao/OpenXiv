import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwind from "@tailwindcss/vite";
import pdfAssets from "./pdf-assets.mjs";

export default defineConfig({
  plugins: [react(), tailwind(), pdfAssets()],
  server: {
    host: "127.0.0.1",
    port: 5178,
    strictPort: true,
    proxy: { "/api": "http://127.0.0.1:8788" },
  },
  build: {
    target: "es2022",
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.includes("/node_modules/pdfjs-dist/")) return "pdf-engine";
          if (id.includes("/node_modules/katex/")) return "katex";
        },
      },
    },
  },
});
