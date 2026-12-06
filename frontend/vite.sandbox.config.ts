import { defineConfig } from "vite";

// The sandbox runtime is a classic script (not a module) so that a frame with no origin can load it
// with a plain <script src>. Output goes next to the page that uses it.
export default defineConfig({
  publicDir: false,
  build: {
    lib: { entry: "src/sandbox/entry.ts", formats: ["iife"], name: "LoomformSandbox", fileName: () => "runtime.js" },
    outDir: "dist/sandbox",
    emptyOutDir: false,
    minify: true,
  },
});
