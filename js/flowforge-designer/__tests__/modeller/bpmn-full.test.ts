import { describe, expect, it } from "vitest";
import { checkFidelity } from "../../src/modeller/bpmn/fidelity.js";
import { parseBpmn, parseBpmnName } from "../../src/modeller/bpmn/parse.js";
import { escapeXml, toBpmn, toBpmnModel } from "../../src/modeller/bpmn/serialize.js";
import type { BpmnModel } from "../../src/modeller/bpmn/types.js";
import { validateBpmn } from "../../src/modeller/bpmn/validate.js";

const SAMPLE = `<?xml version="1.0"?>
<bpmn:definitions xmlns:bpmn="http://www.omg.org/spec/BPMN/20100524/MODEL"
  xmlns:bpmndi="http://www.omg.org/spec/BPMN/20100524/DI"
  xmlns:dc="http://www.omg.org/spec/DD/20100524/DC" targetNamespace="https://example.test">
  <bpmn:process id="Process_claim" name="Claim &amp; Appeal" isExecutable="true">
    <bpmn:laneSet><bpmn:lane id="Lane_ops" name="Ops">
      <bpmn:flowNodeRef>Task_review</bpmn:flowNodeRef>
    </bpmn:lane></bpmn:laneSet>
    <bpmn:startEvent id="Start_1" name="Received"/>
    <bpmn:userTask id="Task_review" name="Review claim"/>
    <bpmn:exclusiveGateway id="GW_1" name="Approved?"/>
    <bpmn:serviceTask id="Task_pay" name="Pay"/>
    <bpmn:subProcess id="Sub_1" name="Audit"/>
    <bpmn:callActivity id="Call_1" name="Notify"/>
    <bpmn:boundaryEvent id="BE_1" attachedToRef="Task_pay" name="Timeout">
      <bpmn:timerEventDefinition/>
    </bpmn:boundaryEvent>
    <bpmn:endEvent id="End_1" name="Closed"/>
    <bpmn:sequenceFlow id="F1" sourceRef="Start_1" targetRef="Task_review"/>
    <bpmn:sequenceFlow id="F2" sourceRef="Task_review" targetRef="GW_1" name="done">
      <bpmn:conditionExpression>approved = true</bpmn:conditionExpression>
    </bpmn:sequenceFlow>
    <bpmn:sequenceFlow id="F3" sourceRef="GW_1" targetRef="End_1"/>
  </bpmn:process>
  <bpmndi:BPMNDiagram id="D1"><bpmndi:BPMNPlane id="P1" bpmnElement="Process_claim">
    <bpmndi:BPMNShape id="S1" bpmnElement="Start_1"><dc:Bounds x="10" y="20" width="36" height="36"/></bpmndi:BPMNShape>
  </bpmndi:BPMNPlane></bpmndi:BPMNDiagram>
</bpmn:definitions>`;

describe("broad BPMN 2.0 support", () => {
	it("parses flow objects, gateways, events, lanes and DI", () => {
		const model = parseBpmn(SAMPLE);
		expect(model.processId).toBe("Process_claim");
		expect(model.name).toBe("Claim & Appeal");
		expect(model.isExecutable).toBe(true);
		expect(model.nodes.map((node) => node.type)).toContain("userTask");
		expect(model.nodes.map((node) => node.type)).toContain("exclusiveGateway");
		expect(model.nodes.map((node) => node.type)).toContain("subProcess");
		expect(model.nodes.map((node) => node.type)).toContain("callActivity");
		const boundary = model.nodes.find((node) => node.id === "BE_1");
		expect(boundary?.eventDefinition).toBe("timer");
		expect(boundary?.attachedToRef).toBe("Task_pay");
		expect(model.nodes.find((node) => node.id === "Start_1")?.x).toBe(10);
		expect(model.flows.find((flow) => flow.id === "F2")?.condition).toBe("approved = true");
		expect(model.lanes[0]?.flowNodeRefs).toEqual(["Task_review"]);
		expect(parseBpmnName(SAMPLE)).toBe("Claim & Appeal");
	});

	it("validates structure and reports concrete issues", () => {
		const model = parseBpmn(SAMPLE);
		expect(validateBpmn(model).ok).toBe(true);

		const broken: BpmnModel = structuredClone(model);
		broken.flows[0]!.targetRef = "missing";
		broken.nodes.push({ id: "BE_2", type: "boundaryEvent", name: "" });
		broken.nodes.push({ ...broken.nodes[0]!, id: "Start_1" });
		const result = validateBpmn(broken);
		expect(result.issues.map((issue) => issue.code)).toEqual([
			"boundary_unattached", "duplicate_id", "bad_target",
		]);

		const empty = validateBpmn({
			processId: "p", name: "", isExecutable: true, nodes: [{ id: "", type: "task", name: "" }],
			flows: [], lanes: [],
		});
		expect(empty.issues.map((issue) => issue.code)).toEqual([
			"empty_id", "no_start", "no_end",
		]);
	});

	it("round-trips through BPMN 2.0 XML with escaped names and layout", () => {
		const model = parseBpmn(SAMPLE);
		const xml = toBpmnModel(model);
		expect(xml).toContain('name="Claim &amp; Appeal"');
		expect(xml).toContain("<bpmn:timerEventDefinition/>");
		expect(xml).toContain("bpmnElement=\"Start_1\"");
		const again = parseBpmn(xml);
		expect(again.nodes).toHaveLength(model.nodes.length);
		expect(again.flows).toHaveLength(model.flows.length);
		expect(again.name).toBe(model.name);
		expect(validateBpmn(again).ok).toBe(true);
		expect(toBpmn("A & B")).toContain('name="A &amp; B"');
		expect(escapeXml("<x>")).toBe("&lt;x&gt;");
	});

	it("reports fidelity gaps beyond the old subset", () => {
		expect(checkFidelity(SAMPLE)).toEqual({ ok: true, unsupported: [] });
		const advanced = '<bpmn:definitions><bpmn:choreographyTask id="C1"/><bpmn:callChoreography id="C2"/></bpmn:definitions>';
		expect(checkFidelity(advanced)).toEqual({ ok: true, unsupported: [] });
		expect(parseBpmn(advanced).nodes.map((node) => node.type)).toEqual([
			"choreographyTask", "callChoreography",
		]);
		expect(checkFidelity("<bpmn:vendorThing/>")).toEqual({
			ok: false, unsupported: ["vendorThing"],
		});
	});
});

describe("advanced BPMN executable mapping", () => {
  it("maps decision tasks and event subprocesses", () => {
    const xml = `<bpmn:definitions xmlns:bpmn="http://www.omg.org/spec/BPMN/20100524/MODEL">
      <bpmn:process id="p" name="Advanced">
        <bpmn:decisionTask id="d1" name="Decide" decisionRef="dmn-1"/>
        <bpmn:subProcess id="es1" triggeredByEvent="true">
          <bpmn:signalEventDefinition/>
        </bpmn:subProcess>
      </bpmn:process>
    </bpmn:definitions>`;
    const model = parseBpmn(xml);
    expect(model.nodes.map((n) => n.type).sort()).toEqual(["decisionTask", "eventSubprocess"]);
    expect(model.nodes.find((n) => n.type === "eventSubprocess")?.eventDefinition).toBe("signal");
    expect(checkFidelity(xml)).toEqual({ ok: true, unsupported: [] });
  });
});
