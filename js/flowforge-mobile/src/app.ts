/** Mobile task inbox: accessible rendering plus optimistic offline actions. */

import { enqueue, syncQueue, type QueuedAction } from "./offline.js";

export interface MobileTask {
	id: string;
	title: string;
	assignee: string | null;
	state: string;
}

export interface TaskActions {
	claim: (taskId: string) => Promise<void>;
	complete: (taskId: string) => Promise<void>;
}

export interface InboxView {
	element: HTMLElement;
	sync: () => Promise<{ sent: number; pending: number }>;
}

function element<K extends keyof HTMLElementTagNameMap>(
	tag: K,
	text?: string,
): HTMLElementTagNameMap[K] {
	const node = document.createElement(tag);
	if (text !== undefined) node.textContent = text;
	return node;
}

export function renderInbox(
	tasks: MobileTask[],
	actions: TaskActions,
	send: (action: QueuedAction) => Promise<void>,
): InboxView {
	const list = element("ul");
	list.setAttribute("role", "list");
	list.setAttribute("aria-label", "Tasks");

	for (const task of tasks) {
		const item = element("li");
		const title = element("h2", task.title);
		const state = element("p", `State: ${task.state}`);
		const assignee = element("p", task.assignee ? `Assigned to ${task.assignee}` : "Unassigned");
		item.append(title, state, assignee);

		const claim = element("button", "Claim");
		claim.type = "button";
		claim.setAttribute("aria-label", `Claim task ${task.title}`);
		claim.addEventListener("click", () => {
			enqueue({ kind: "claim", taskId: task.id });
			void voidPromise(actions.claim(task.id));
		});

		const complete = element("button", "Complete");
		complete.type = "button";
		complete.setAttribute("aria-label", `Complete task ${task.title}`);
		complete.addEventListener("click", () => {
			enqueue({ kind: "complete", taskId: task.id });
			void voidPromise(actions.complete(task.id));
		});

		item.append(claim, complete);
		list.append(item);
	}

	const banner = element("p", "");
	banner.setAttribute("role", "status");
	banner.id = "sync-status";

	const root = element("main");
	root.id = "main";
	const heading = element("h1", "FlowForge tasks");
	root.append(heading, banner, list);

	return {
		element: root,
		sync: async () => {
			const result = await syncQueue(send);
			banner.textContent = result.pending
				? `${result.sent} sent, ${result.pending} waiting offline`
				: `${result.sent} actions synced`;
			return result;
		},
	};
}

async function voidPromise(promise: Promise<void>): Promise<void> {
	try {
		await promise;
	} catch {
		// Offline-first: the queued action remains for the next sync.
	}
}

export function registerServiceWorker(path = "/sw.js"): Promise<ServiceWorkerRegistration | null> {
	if (!("serviceWorker" in navigator)) return Promise.resolve(null);
	return navigator.serviceWorker.register(path);
}
