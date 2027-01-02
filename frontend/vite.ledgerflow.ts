import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";

export default defineConfig({
  root: "ledgerflow",
  plugins: [react()],
  server: {
    host: "localhost",
    port: 5174,
    strictPort: true,
    proxy: {
      "/api/v2": { target: "http://127.0.0.1:8001", changeOrigin: true },
    },
  },
  build: {
    outDir: "../dist/ledgerflow",
    emptyOutDir: true,
    rolldownOptions: {
      input: {
        app: fileURLToPath(new URL("./ledgerflow/index.html", import.meta.url)),
        demo: fileURLToPath(
          new URL("./ledgerflow/demo/index.html", import.meta.url),
        ),
      },
    },
  },
});
