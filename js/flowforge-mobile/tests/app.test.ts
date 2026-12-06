import { beforeEach, describe, expect, it, vi } from "vitest";
import { registerServiceWorker, renderInbox, type MobileTask } from "../src/app.js";
import { QUEUE_KEY } from "../src/offline.js";

const TASKS: MobileTask[] = [
	{ id: "t1", title: "Review <claim>", assignee: null, state: "pending" },
	{ id: "t2", title: "Pay invoice", assignee: "ada", state: "active" },
];

describe("mobile inbox", () => {
	beforeEach(() => localStorage.clear());

	it("renders accessible, escaped markup", () => {
		const view = renderInbox(TASKS, {
			claim: async () => undefined,
			complete: async () => undefined,
		}, async () => undefined);
		expect(view.element.tagName).toBe("MAIN");
		expect(view.element.id).toBe("main");
		expect(view.element.querySelector("ul")?.getAttribute("aria-label")).toBe("Tasks");
		expect(view.element.querySelectorAll("li")).toHaveLength(2);
		expect(view.element.querySelector("h2")?.textContent).toBe("Review <claim>");
		expect(view.element.querySelector("h2")?.innerHTML).toBe("Review &lt;claim&gt;");
		expect(view.element.querySelectorAll("button[aria-label]")).toHaveLength(4);
	});

	it("queues actions and reports sync status", async () => {
		const claim = vi.fn(async () => undefined);
		const complete = vi.fn(async () => undefined);
		const view = renderInbox(TASKS, { claim, complete }, async () => undefined);
		const buttons = view.element.querySelectorAll("button");
		buttons[0]!.click();
		await Promise.resolve();
		expect(claim).toHaveBeenCalledWith("t1");
		expect(JSON.parse(localStorage.getItem(QUEUE_KEY) ?? "[]")).toHaveLength(1);

		const result = await view.sync();
		expect(result).toEqual({ sent: 1, pending: 0 });
		expect(view.element.querySelector("#sync-status")?.textContent).toBe("1 actions synced");
	});

	it("survives rejected actions and reports pending count", async () => {
		const view = renderInbox(TASKS, {
			claim: async () => { throw new Error("offline"); },
			complete: async () => undefined,
		}, async () => { throw new Error("offline"); });
		view.element.querySelector("button")!.click();
		await Promise.resolve();
		await Promise.resolve();
		const result = await view.sync();
		expect(result).toEqual({ sent: 0, pending: 1 });
		expect(view.element.querySelector("#sync-status")?.textContent).toBe("0 sent, 1 waiting offline");
	});

	it("registers the service worker only when supported", async () => {
		const register = vi.fn(async () => ({}) as ServiceWorkerRegistration);
		Object.defineProperty(window.navigator, "serviceWorker", {
			configurable: true, value: { register },
		});
		await registerServiceWorker("/sw.js");
		expect(register).toHaveBeenCalledWith("/sw.js");

		Reflect.deleteProperty(window.navigator, "serviceWorker");
		expect(await registerServiceWorker()).toBeNull();
	});
});
