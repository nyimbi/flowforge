/** BPMN 2.0 model types used by the modeller importer/exporter. */

export type BpmnNodeType =
	| "startEvent"
	| "endEvent"
	| "intermediateCatchEvent"
	| "intermediateThrowEvent"
	| "boundaryEvent"
	| "task"
	| "userTask"
	| "serviceTask"
	| "scriptTask"
	| "subProcess"
	| "callActivity"
	| "exclusiveGateway"
	| "parallelGateway"
	| "inclusiveGateway"
	| "eventBasedGateway"
	| "complexGateway"
	| "adHocSubProcess"
	| "transaction"
	| "choreographyTask"
	| "callChoreography"
	| "decisionTask"
	| "businessRuleTask"
	| "eventSubprocess";

export interface BpmnNode {
	id: string;
	type: BpmnNodeType;
	name: string;
	attachedToRef?: string;
	eventDefinition?: string;
	x?: number;
	y?: number;
}

export interface BpmnFlow {
	id: string;
	sourceRef: string;
	targetRef: string;
	name?: string;
	condition?: string;
}

export interface BpmnLane {
	id: string;
	name: string;
	flowNodeRefs: string[];
}

export interface BpmnModel {
	processId: string;
	name: string;
	isExecutable: boolean;
	nodes: BpmnNode[];
	flows: BpmnFlow[];
	lanes: BpmnLane[];
}

export function emptyModel(): BpmnModel {
	return {
		processId: "Process_1",
		name: "Unnamed",
		isExecutable: true,
		nodes: [],
		flows: [],
		lanes: [],
	};
}
