import { render, fireEvent, screen } from "@testing-library/react";
import axe from "axe-core";
import { describe, expect, it } from "vitest";

import { Designer } from "../src/Designer.js";
import { sampleForm, sampleWorkflow } from "../src/fixtures.js";
import { createDesignerStore } from "../src/store.js";

// Color contrast needs layout and computed styles, which jsdom does not provide.
const RULES = { "color-contrast": { enabled: false } };

const violationsOf = async (node: Element): Promise<string[]> => {
	const result = await axe.run(node, { rules: RULES });
	return result.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`);
};

describe("Designer accessibility (axe)", () => {
	it.each(["canvas", "form", "validation", "simulation", "diff"])("has no violations on the %s tab", async (tab) => {
		const baseline = sampleWorkflow();
		const store = createDesignerStore({ workflow: baseline, form: sampleForm() });
		const { container, unmount } = render(
			<Designer store={store} compareTo={baseline} withReactFlow={false} />,
		);
		fireEvent.click(screen.getByTestId(`tab-${tab}`));
		expect(await violationsOf(container)).toEqual([]);
		unmount();
	});
});

describe("accessibility gate canary", () => {
	it("flags a known violation so the gate is shown to detect failures", async () => {
		const { container, unmount } = render(
			<div>
				<img src="x.png" />
				<button type="button" />
			</div>,
		);
		const found = await violationsOf(container);
		expect(found.some((v) => v.startsWith("image-alt"))).toBe(true);
		expect(found.some((v) => v.startsWith("button-name"))).toBe(true);
		unmount();
	});
});
