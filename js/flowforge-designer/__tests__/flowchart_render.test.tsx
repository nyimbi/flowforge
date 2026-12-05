import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Designer } from "../src/Designer.js";
import { sampleWorkflow } from "../src/fixtures.js";
import { createDesignerStore } from "../src/store.js";

describe("Flowchart rendering through ReactFlow", () => {
	it("draws each state with its flowchart shape in flowchart layout", () => {
		const wf = sampleWorkflow();
		const store = createDesignerStore({ workflow: wf });
		render(<Designer store={store} />);

		expect(document.querySelectorAll("[data-testid^='flowchart-node-']").length).toBe(0);

		fireEvent.click(screen.getByTestId("layout-flowchart"));
		const shapes = document.querySelectorAll("[data-testid^='flowchart-node-']");
		expect(shapes.length).toBe(wf.states.length);
		const terminals = wf.states.filter((st) => st.kind.startsWith("terminal")).length;
		expect(document.querySelectorAll("[data-testid='flowchart-node-terminal']").length).toBe(terminals);
	});
});
