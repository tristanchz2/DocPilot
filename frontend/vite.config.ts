import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: {
    watch: {
      // Docker Desktop may not forward Windows/macOS filesystem events.
      usePolling: true,
      interval: 250,
    },
    hmr: {
      clientPort: 5173,
    },
  },
});
