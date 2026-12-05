import { describe, expect, it } from "vitest";

// WCAG 2.x relative luminance and contrast ratio for #rrggbb colors.
const channel = (c: number): number => {
	const v = c / 255;
	return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
};
const luminance = (hex: string): number => {
	const n = parseInt(hex.slice(1), 16);
	return 0.2126 * channel((n >> 16) & 255) + 0.7152 * channel((n >> 8) & 255) + 0.0722 * channel(n & 255);
};
const ratio = (fg: string, bg: string): number => {
	const [hi, lo] = [luminance(fg), luminance(bg)].sort((a, b) => b - a);
	return (hi + 0.05) / (lo + 0.05);
};

// Text colors and backgrounds used by the designer's status bar, banners, and overview.
const PAIRS: Array<[string, string, string]> = [
	["status error", "#b91c1c", "#f8fafc"],
	["status warning", "#92400e", "#f8fafc"],
	["status ok", "#166534", "#f8fafc"],
	["muted text", "#475569", "#ffffff"],
	["policy line", "#4b5563", "#ffffff"],
	["read-only banner", "#92400e", "#fff7ed"],
	["breaking impact", "#b91c1c", "#ffffff"],
	["additive impact", "#166534", "#ffffff"],
	["cosmetic impact", "#475569", "#ffffff"],
];

describe("designer text contrast (WCAG AA, 4.5:1)", () => {
	it.each(PAIRS)("%s meets 4.5:1", (_name, fg, bg) => {
		expect(ratio(fg, bg)).toBeGreaterThanOrEqual(4.5);
	});

	it("canary: a known low-contrast pair fails the threshold", () => {
		expect(ratio("#cccccc", "#ffffff")).toBeLessThan(4.5);
	});
});
