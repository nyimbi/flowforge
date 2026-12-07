import path from "node:path";
import { fileURLToPath } from "node:url";

import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const here = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(here, "../../..");
const jsRoot = path.resolve(repoRoot, "js");
const reactRoot = path.resolve(jsRoot, "flowforge-designer/node_modules");

/** Mount real workspace components for documentation screenshots. */
export default defineConfig({
	root: here,
	plugins: [react()],
	resolve: {
		alias: [
			{ find: "@flowforge/designer", replacement: path.join(jsRoot, "flowforge-designer/src/index.ts") },
			{ find: "@flowforge/jtbd-editor", replacement: path.join(jsRoot, "flowforge-jtbd-editor/src/index.ts") },
			{ find: "@flowforge/ops-console", replacement: path.join(jsRoot, "flowforge-ops-console/src/index.ts") },
			{ find: "@flowforge/mobile", replacement: path.join(jsRoot, "flowforge-mobile/src/index.ts") },
			{ find: "@flowforge/types", replacement: path.join(jsRoot, "flowforge-types/src/index.ts") },
			{ find: "@flowforge/renderer", replacement: path.join(jsRoot, "flowforge-renderer/src/index.ts") },
			// One React instance for every workspace component.
			{ find: /^react$/, replacement: path.join(reactRoot, "react") },
			{ find: /^react\/(.*)$/, replacement: path.join(reactRoot, "react", "$1") },
			{ find: /^react-dom$/, replacement: path.join(reactRoot, "react-dom") },
			{ find: /^react-dom\/(.*)$/, replacement: path.join(reactRoot, "react-dom", "$1") },
		],
	},
	server: {
		host: "127.0.0.1",
		fs: { allow: [repoRoot] },
	},
});
