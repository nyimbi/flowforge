import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

import { EXPRESSION_OPERATORS } from "../src/expr.js";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const MANIFEST = path.resolve(
	HERE,
	"..",
	"..",
	"..",
	"python",
	"flowforge-core",
	"src",
	"flowforge",
	"expr",
	"operators.json",
);

describe("expression operators match the shared manifest", () => {
	const manifest: string[] = JSON.parse(readFileSync(MANIFEST, "utf-8")).operators;

	it("implements exactly the operators the Python runtime ships", () => {
		expect([...EXPRESSION_OPERATORS].sort()).toEqual([...manifest].sort());
	});
});
