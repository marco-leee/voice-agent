import { defineConfig } from "vite";
import { resolve } from "node:path";

export default defineConfig({
	build: {
		outDir: "static",
		emptyOutDir: false,
		lib: {
			entry: resolve(__dirname, "src/lib/audio/preprocess.processor.ts"),
			formats: ["es"],
			fileName: () => "preprocess.processor.js",
		},
		rollupOptions: {},
		target: "esnext",
		minify: false,
	},
});
