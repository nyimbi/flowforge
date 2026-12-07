/** Namespace-tolerant BPMN 2.0 parser for the modeller. */

import { emptyModel, type BpmnFlow, type BpmnModel, type BpmnNode, type BpmnNodeType } from "./types.js";

const NODE_TAGS: BpmnNodeType[] = [
	"startEvent", "endEvent", "intermediateCatchEvent", "intermediateThrowEvent",
	"boundaryEvent", "userTask", "serviceTask", "scriptTask", "task",
	"subProcess", "callActivity", "exclusiveGateway", "parallelGateway",
	"inclusiveGateway", "eventBasedGateway", "complexGateway",
	"adHocSubProcess", "transaction", "choreographyTask", "callChoreography",
	"decisionTask", "businessRuleTask",
];

function attr(tag: string, key: string): string | undefined {
	const match = tag.match(new RegExp(`\\b${key}\\s*=\\s*["']([^"']*)["']`));
	return match?.[1];
}

function decode(value: string | undefined): string {
	if (!value) return "";
	return value.replace(/&lt;/g, "<").replace(/&gt;/g, ">")
		.replace(/&quot;/g, '"').replace(/&apos;/g, "'")
		.replace(/&amp;/g, "&");
}

function local(tag: string): string {
	return tag.replace(/^<\/?(?:\w+:)?/, "").replace(/[\s/>].*$/, "");
}

function elements(xml: string, name: string): string[] {
	const re = new RegExp(`<(?:\\w+:)?${name}(?=[\\s/>])[^>]*?/>|<(?:\\w+:)?${name}(?=[\\s/>])[^>]*>[\\s\\S]*?<\\/(?:\\w+:)?${name}>`, "g");
	return xml.match(re) ?? [];
}

/** Parse BPMN XML (namespaced or bare) into a modeller-neutral model. */
export function parseBpmn(xml: string): BpmnModel {
	const model = emptyModel();
	const process = elements(xml, "process")[0] ?? "<process/>";
	model.processId = attr(process, "id") ?? model.processId;
	model.name = decode(attr(process, "name")) || model.name;
	model.isExecutable = attr(process, "isExecutable") !== "false";

	for (const tag of NODE_TAGS) {
		for (const element of elements(xml, tag)) {
			const id = attr(element, "id");
			if (!id) continue;
			const triggered = tag === "subProcess" && attr(element, "triggeredByEvent") === "true";
			const nodeType = triggered ? "eventSubprocess" : tag === "businessRuleTask" ? "decisionTask" : tag;
			const node: BpmnNode = { id, type: nodeType, name: decode(attr(element, "name")) };
			node.attachedToRef = attr(element, "attachedToRef");
			const eventDef = elements(element, "timerEventDefinition")[0]
				?? elements(element, "messageEventDefinition")[0]
				?? elements(element, "signalEventDefinition")[0]
				?? elements(element, "errorEventDefinition")[0]
				?? elements(element, "compensateEventDefinition")[0]
				?? elements(element, "escalationEventDefinition")[0];
			if (eventDef) node.eventDefinition = local(eventDef).replace("EventDefinition", "");
			model.nodes.push(node);
		}
	}

	// DI shapes live under BPMNDiagram/BPMNPlane, not inside flow nodes.
	for (const shape of [...elements(xml, "BPMNShape"), ...elements(xml, "Shape")]) {
		const ref = attr(shape, "bpmnElement");
		const bounds = elements(shape, "Bounds")[0];
		const node = ref ? model.nodes.find((candidate) => candidate.id === ref) : undefined;
		if (!node || !bounds) continue;
		node.x = Number(attr(bounds, "x") ?? 0);
		node.y = Number(attr(bounds, "y") ?? 0);
	}

	for (const element of elements(xml, "sequenceFlow")) {
		const id = attr(element, "id");
		const sourceRef = attr(element, "sourceRef");
		const targetRef = attr(element, "targetRef");
		if (!id || !sourceRef || !targetRef) continue;
		const flow: BpmnFlow = { id, sourceRef, targetRef };
		flow.name = decode(attr(element, "name")) || undefined;
		const condition = elements(element, "conditionExpression")[0];
		if (condition) flow.condition = condition.replace(/^<[^>]+>/, "").replace(/<\/[^>]+>$/, "").trim();
		model.flows.push(flow);
	}

	for (const lane of elements(xml, "lane")) {
		const id = attr(lane, "id");
		if (!id) continue;
		model.lanes.push({
			id,
			name: decode(attr(lane, "name")) || id,
			flowNodeRefs: elements(lane, "flowNodeRef")
				.map((ref) => ref.replace(/^<[^>]+>/, "").replace(/<\/[^>]+>$/, "").trim())
				.filter(Boolean),
		});
	}
	return model;
}

/** Backwards-compatible name-only helper. */
export function parseBpmnName(xml: string): string {
	return parseBpmn(xml).name;
}
