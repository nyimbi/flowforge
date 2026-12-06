/** BPMN 2.0 serializer for the modeller (XML + BPMNDI layout). */

import type { BpmnModel } from "./types.js";

const BPMN_NS = "http://www.omg.org/spec/BPMN/20100524/MODEL";
const BPMNDI_NS = "http://www.omg.org/spec/BPMN/20100524/DI";
const DC_NS = "http://www.omg.org/spec/DD/20100524/DC";
const DI_NS = "http://www.omg.org/spec/DD/20100524/DI";

export function escapeXml(text: string): string {
	return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
		.replace(/"/g, "&quot;").replace(/'/g, "&apos;");
}

function attributes(values: Record<string, string | undefined>): string {
	return Object.entries(values)
		.filter(([, value]) => value !== undefined && value !== "")
		.map(([key, value]) => ` ${key}="${escapeXml(String(value))}"`)
		.join("");
}

export function toBpmnModel(model: BpmnModel): string {
	const lines = [
		'<?xml version="1.0" encoding="UTF-8"?>',
		`<bpmn:definitions xmlns:bpmn="${BPMN_NS}" xmlns:bpmndi="${BPMNDI_NS}"` +
			` xmlns:dc="${DC_NS}" xmlns:di="${DI_NS}"` +
			` targetNamespace="https://flowforge.dev/bpmn" id="Definitions_1">`,
	];

	lines.push(
		`  <bpmn:process${attributes({
			id: model.processId, name: model.name,
			isExecutable: String(model.isExecutable),
		})}>`,
	);
	if (model.lanes.length) {
		lines.push('    <bpmn:laneSet id="LaneSet_1">');
		for (const lane of model.lanes) {
			lines.push(`      <bpmn:lane${attributes({ id: lane.id, name: lane.name })}>`);
			for (const ref of lane.flowNodeRefs) {
				lines.push(`        <bpmn:flowNodeRef>${escapeXml(ref)}</bpmn:flowNodeRef>`);
			}
			lines.push("      </bpmn:lane>");
		}
		lines.push("    </bpmn:laneSet>");
	}
	for (const node of model.nodes) {
		const head = `    <bpmn:${node.type}${attributes({
			id: node.id, name: node.name, attachedToRef: node.attachedToRef,
		})}`;
		if (node.eventDefinition) {
			lines.push(head, `      <bpmn:${node.eventDefinition}EventDefinition/>`, `    </bpmn:${node.type}>`);
		} else {
			lines.push(`${head}/>`);
		}
	}
	for (const flow of model.flows) {
		const head = `    <bpmn:sequenceFlow${attributes({
			id: flow.id, sourceRef: flow.sourceRef, targetRef: flow.targetRef, name: flow.name,
		})}`;
		if (flow.condition) {
			lines.push(head, `      <bpmn:conditionExpression>${escapeXml(flow.condition)}</bpmn:conditionExpression>`, "    </bpmn:sequenceFlow>");
		} else {
			lines.push(`${head}/>`);
		}
	}
	lines.push("  </bpmn:process>", '  <bpmndi:BPMNDiagram id="BPMNDiagram_1">');
	lines.push(`    <bpmndi:BPMNPlane id="BPMNPlane_1" bpmnElement="${escapeXml(model.processId)}">`);
	for (const node of model.nodes) {
		if (node.x === undefined || node.y === undefined) continue;
		lines.push(`      <bpmndi:BPMNShape id="Shape_${escapeXml(node.id)}" bpmnElement="${escapeXml(node.id)}">`);
		lines.push(`        <dc:Bounds x="${node.x}" y="${node.y}" width="100" height="80"/>`);
		lines.push("      </bpmndi:BPMNShape>");
	}
	for (const flow of model.flows) {
		lines.push(`      <bpmndi:BPMNEdge id="Edge_${escapeXml(flow.id)}" bpmnElement="${escapeXml(flow.id)}">`);
		lines.push('        <di:waypoint x="0" y="0"/><di:waypoint x="100" y="80"/>');
		lines.push("      </bpmndi:BPMNEdge>");
	}
	lines.push("    </bpmndi:BPMNPlane>", "  </bpmndi:BPMNDiagram>", "</bpmn:definitions>");
	return lines.join("\n");
}

/** Legacy minimal export kept for existing callers. */
export function toBpmn(name: string): string {
	return toBpmnModel({
		processId: "p1", name, isExecutable: false, nodes: [], flows: [], lanes: [],
	});
}
