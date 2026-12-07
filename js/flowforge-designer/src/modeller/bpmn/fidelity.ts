/** BPMN fidelity check: report extension/unknown constructs the parser drops. */

export interface FidelityResult {
	ok: boolean;
	unsupported: string[];
}

const SUPPORTED = new Set([
	"definitions", "process", "laneSet", "lane", "flowNodeRef",
	"startEvent", "endEvent", "intermediateCatchEvent", "intermediateThrowEvent",
	"boundaryEvent", "task", "userTask", "serviceTask", "scriptTask",
	"subProcess", "callActivity", "adHocSubProcess", "transaction",
	"choreographyTask", "callChoreography", "decisionTask",
	"businessRuleTask", "eventSubprocess", "triggeredByEvent",
	"exclusiveGateway", "parallelGateway", "inclusiveGateway",
	"eventBasedGateway", "complexGateway",
	"sequenceFlow", "conditionExpression",
	"timerEventDefinition", "messageEventDefinition", "signalEventDefinition",
	"errorEventDefinition", "compensateEventDefinition", "escalationEventDefinition",
	"documentation", "dataObject", "dataObjectReference", "dataStoreReference",
	"textAnnotation", "association", "messageFlow",
	"BPMNDiagram", "BPMNPlane", "BPMNShape", "BPMNEdge", "Bounds", "waypoint",
]);

export function checkFidelity(bpmnXml: string): FidelityResult {
	const found = [...bpmnXml.matchAll(/<(?:[\w-]+:)?([A-Za-z][\w-]*)/g)].map((match) => match[1]!);
	const unsupported = [...new Set(found.filter((tag) => !SUPPORTED.has(tag)))];
	return { ok: unsupported.length === 0, unsupported };
}
