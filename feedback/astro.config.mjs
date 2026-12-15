import { defineConfig } from "astro/config";
import { confirmSubmissions } from "./confirm-submissions.mjs";
import { protectBoard } from "./protect-board.mjs";

export default defineConfig({
  base: "/feedback/",
  trailingSlash: "always",
  devToolbar: { enabled: false },
  vite: {
    plugins: [confirmSubmissions(), protectBoard()],
    server: {
      strictPort: true,
      fs: { allow: [".", "../map76/static/brand.css"] },
    },
  },
});
