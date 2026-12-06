/** Structural validation for parsed BPMN models. */

import type { BpmnModel } from "./types.js";

export interface ValidationIssue {
	code: string;
	message: string;
	ref?: string;
}

export function validateBpmn(model: BpmnModel): { ok: boolean; issues: ValidationIssue[] } {
	const issues: ValidationIssue[] = [];
	const ids = new Set(model.nodes.map((node) => node.id));
	const seen = new Set<string>();
	for (const node of model.nodes) {
		if (!node.id) {
			issues.push({ code: "empty_id", message: "node has no id" });
		} else if (seen.has(node.id)) {
			issues.push({ code: "duplicate_id", message: "duplicate node id", ref: node.id });
		}
		seen.add(node.id);
		if (node.type === "boundaryEvent" && !node.attachedToRef) {
			issues.push({
				code: "boundary_unattached", message: "boundary event has no attachedToRef", ref: node.id,
			});
		} else if (node.attachedToRef && !ids.has(node.attachedToRef)) {
			issues.push({
				code: "boundary_missing_host", message: "boundary host not found", ref: node.attachedToRef,
			});
		}
	}
	if (!model.nodes.some((node) => node.type === "startEvent")) {
		issues.push({ code: "no_start", message: "process needs a start event" });
	}
	if (!model.nodes.some((node) => node.type === "endEvent")) {
		issues.push({ code: "no_end", message: "process needs an end event" });
	}
	for (const flow of model.flows) {
		if (!ids.has(flow.sourceRef)) {
			issues.push({ code: "bad_source", message: "sequenceFlow source not found", ref: flow.sourceRef });
		}
		if (!ids.has(flow.targetRef)) {
			issues.push({ code: "bad_target", message: "sequenceFlow target not found", ref: flow.targetRef });
		}
	}
	return { ok: issues.length === 0, issues };
}
