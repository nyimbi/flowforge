import { readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, it } from "vitest";

const read = (name: string) => readFileSync(join(process.cwd(), "public", name), "utf8");

it("ships an installable manifest", () => {
	const manifest = JSON.parse(read("manifest.webmanifest"));
	expect(manifest.display).toBe("standalone");
	expect(manifest.start_url).toBe("/");
	expect(manifest.icons[0].src).toBe("/icon.svg");
});

it("caches the shell and serves offline fallbacks", () => {
	const worker = read("sw.js");
	expect(worker).toContain('caches.open(CACHE)');
	expect(worker).toContain('cache.addAll(SHELL)');
	expect(worker).toContain('caches.match(request)');
	expect(worker).toContain('"message"');
});

it("ships an icon", () => {
	expect(read("icon.svg")).toContain("<svg");
});
