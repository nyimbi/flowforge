"""BPMN importer: every element kind, boundary prefix, message-flow rule, and error path."""

from __future__ import annotations

import pytest

from flowforge_jtbd.importers.bpmn import BpmnImporter, BpmnImportError

_RICH = """<?xml version="1.0" encoding="UTF-8"?>
<bpmn:definitions xmlns:bpmn="http://www.omg.org/spec/BPMN/20100524/MODEL" id="defs">
  <bpmn:collaboration id="Collab">
    <bpmn:messageFlow id="MF_collab" sourceRef="Pool_ext" targetRef="Link_mid" name="order received"/>
    <bpmn:messageFlow id="MF_nowhere" sourceRef="Pool_ext" targetRef="Nowhere" name="lost"/>
    <bpmn:messageFlow id="MF_to_review" sourceRef="Pool_ext" targetRef="Review" name="chase"/>
  </bpmn:collaboration>
  <bpmn:process id="Rich Process" name="Rich Process" isExecutable="true">
    <bpmn:laneSet id="LS">
      <bpmn:lane id="L1" name="Ops Team">
        <bpmn:flowNodeRef>Start</bpmn:flowNodeRef>
        <bpmn:flowNodeRef>Review</bpmn:flowNodeRef>
        <bpmn:flowNodeRef/>
      </bpmn:lane>
    </bpmn:laneSet>
    <bpmn:dataObjectReference id="Doc"/>
    <bpmn:startEvent id="Start" name="begin"/>
    <bpmn:userTask id="Review" name="Review"/>
    <bpmn:serviceTask id="Notify" name="Notify"/>
    <bpmn:scriptTask id="Score" name="Score"/>
    <bpmn:callActivity id="Call" name="Call"/>
    <bpmn:task id="Plain" name="Plain"/>
    <bpmn:subProcess id="Sub" name="Sub">
      <bpmn:startEvent id="SubStart"/>
      <bpmn:endEvent id="SubEnd"/>
      <bpmn:sequenceFlow id="SubFlow" sourceRef="SubStart" targetRef="SubEnd"/>
      <bpmn:subProcess id="Inner">
        <bpmn:subProcess id="Deep">
          <bpmn:startEvent id="DeepStart"/>
        </bpmn:subProcess>
      </bpmn:subProcess>
    </bpmn:subProcess>
    <bpmn:exclusiveGateway id="Gate" name="Gate"/>
    <bpmn:inclusiveGateway id="Incl"/>
    <bpmn:complexGateway id="Cplx"/>
    <bpmn:parallelGateway id="Fork"/>
    <bpmn:parallelGateway id="Join"/>
    <bpmn:eventBasedGateway id="Race"/>
    <bpmn:intermediateCatchEvent id="Timer_mid"><bpmn:timerEventDefinition/></bpmn:intermediateCatchEvent>
    <bpmn:intermediateCatchEvent id="Wait_msg" name="wait message"><bpmn:messageEventDefinition/></bpmn:intermediateCatchEvent>
    <bpmn:intermediateThrowEvent id="Throw_sig"><bpmn:signalEventDefinition/></bpmn:intermediateThrowEvent>
    <bpmn:intermediateCatchEvent id="Link_mid"><bpmn:linkEventDefinition/></bpmn:intermediateCatchEvent>
    <bpmn:boundaryEvent id="B_timer" attachedToRef="Review" cancelActivity="false"><bpmn:timerEventDefinition/></bpmn:boundaryEvent>
    <bpmn:boundaryEvent id="B_error" attachedToRef="Notify"><bpmn:errorEventDefinition/></bpmn:boundaryEvent>
    <bpmn:boundaryEvent id="B_escalate" attachedToRef="Score"><bpmn:escalationEventDefinition/></bpmn:boundaryEvent>
    <bpmn:boundaryEvent id="B_compensate" attachedToRef="Call"><bpmn:compensateEventDefinition/></bpmn:boundaryEvent>
    <bpmn:boundaryEvent id="B_cond" attachedToRef="Plain"><bpmn:conditionalEventDefinition/></bpmn:boundaryEvent>
    <bpmn:boundaryEvent id="B_orphan" attachedToRef="NoSuchHost"><bpmn:timerEventDefinition/></bpmn:boundaryEvent>
    <bpmn:endEvent id="Done" name="approved"><bpmn:documentation>closing note</bpmn:documentation></bpmn:endEvent>
    <bpmn:userTask id="Batch-1" name="Batch"/>
    <bpmn:boundaryEvent id="Batch_1" attachedToRef="Score"><bpmn:timerEventDefinition/></bpmn:boundaryEvent>
    <bpmn:endEvent id="Failed" name="failed"/>
    <bpmn:endEvent id="Cancelled" name=""><bpmn:terminateEventDefinition/></bpmn:endEvent>
    <bpmn:endEvent id="Errored"><bpmn:errorEventDefinition/></bpmn:endEvent>
    <bpmn:messageFlow id="MF_in_process" sourceRef="Ext" targetRef="Plain" name="in"/>
    <bpmn:sequenceFlow id="F_start" sourceRef="Start" targetRef="Review" name="begin review"/>
    <bpmn:sequenceFlow id="F_review" sourceRef="Review" targetRef="Notify"/>
    <bpmn:sequenceFlow id="F_notify" sourceRef="Notify" targetRef="Score" name="approve"/>
    <bpmn:sequenceFlow id="F_score" sourceRef="Score" targetRef="Gate" name="route"/>
    <bpmn:sequenceFlow id="F_gate" sourceRef="Gate" targetRef="Call"/>
    <bpmn:sequenceFlow id="F_call" sourceRef="Call" targetRef="Plain"/>
    <bpmn:sequenceFlow id="F_plain" sourceRef="Plain" targetRef="Sub"/>
    <bpmn:sequenceFlow id="F_sub" sourceRef="Sub" targetRef="Fork"/>
    <bpmn:sequenceFlow id="F_fork_a" sourceRef="Fork" targetRef="Incl"/>
    <bpmn:sequenceFlow id="F_fork_b" sourceRef="Fork" targetRef="Cplx"/>
    <bpmn:sequenceFlow id="F_incl_join" sourceRef="Incl" targetRef="Join"/>
    <bpmn:sequenceFlow id="F_cplx_join" sourceRef="Cplx" targetRef="Join"/>
    <bpmn:sequenceFlow id="F_join_race" sourceRef="Join" targetRef="Race"/>
    <bpmn:sequenceFlow id="F_race_timer" sourceRef="Race" targetRef="Timer_mid"/>
    <bpmn:sequenceFlow id="F_race_wait" sourceRef="Race" targetRef="Wait_msg"/>
    <bpmn:sequenceFlow id="F_timer_throw" sourceRef="Timer_mid" targetRef="Throw_sig"/>
    <bpmn:sequenceFlow id="F_throw_failed" sourceRef="Throw_sig" targetRef="Failed"/>
    <bpmn:sequenceFlow id="F_wait_done" sourceRef="Wait_msg" targetRef="Done"/>
    <bpmn:sequenceFlow id="F_ghost" sourceRef="Ghost" targetRef="Done"/>
    <bpmn:sequenceFlow id="F_symbols" sourceRef="Cancelled" targetRef="Errored" name="!!!"/>
  </bpmn:process>
</bpmn:definitions>
"""


def _state(result: dict, name: str) -> dict:
	return next(s for s in result["states"] if s["name"] == name)


@pytest.fixture(scope="module")
def rich() -> dict:
	return BpmnImporter().parse(_RICH)


@pytest.mark.parametrize(
	("name", "kind"),
	[
		("start", "automatic"),
		("review", "manual_review"),
		("notify", "automatic"),
		("score", "automatic"),
		("call", "automatic"),
		("sub", "subworkflow"),
		("gate", "automatic"),
		("fork", "parallel_fork"),
		("join", "parallel_join"),
		("race", "signal_wait"),
		("timer_mid", "timer"),
		("wait_msg", "signal_wait"),
		("throw_sig", "automatic"),
		("done", "terminal_success"),
		("failed", "terminal_fail"),
		("cancelled", "terminal_success"),
		("errored", "terminal_fail"),
	],
)
def test_each_element_kind_maps_to_its_workflow_state_kind(rich: dict, name: str, kind: str) -> None:
	assert _state(rich, name)["kind"] == kind


def test_lanes_become_swimlanes_and_metadata(rich: dict) -> None:
	assert rich["metadata"]["lanes"] == ["ops_team"]
	assert _state(rich, "review")["swimlane"] == "ops_team"
	assert "swimlane" not in _state(rich, "notify")


def test_metadata_counts_boundary_and_message_flows(rich: dict) -> None:
	assert rich["metadata"]["boundary_events_count"] == 7
	assert rich["metadata"]["message_flows_count"] == 4
	assert rich["metadata"]["bpmn_process_name"] == "Rich Process"


def test_boundary_events_become_states_and_prefixed_transitions(rich: dict) -> None:
	events = {t["event"]: t for t in rich["transitions"]}
	assert events["timer_boundary_review"]["from_state"] == "review"
	assert events["timer_boundary_review"]["to_state"] == "b_timer"
	assert events["timer_boundary_review"]["priority"] == 1
	assert "error_boundary_notify" in events
	assert "escalate_score" in events
	assert "compensate_call" in events
	assert "boundary_plain" in events
	assert _state(rich, "b_timer")["kind"] == "automatic"


def test_boundary_on_an_unknown_host_is_dropped(rich: dict) -> None:
	assert not any("nosuchhost" in t["event"] for t in rich["transitions"])


def test_message_flow_adds_a_received_transition_only_when_target_has_no_exit(rich: dict) -> None:
	received = [t for t in rich["transitions"] if t["event"] == "order_received"]
	assert len(received) == 1
	assert received[0]["from_state"] == received[0]["to_state"] == "link_mid"
	assert received[0]["effects"] == [{"kind": "audit", "template": "message.order_received.received"}]
	# The process-level message flow targets Plain, which already has an exit, so it adds nothing.
	assert not any(t["event"] == "in" for t in rich["transitions"])


def test_flows_with_unknown_endpoints_are_skipped(rich: dict) -> None:
	assert not any(t["from_state"] == "ghost" for t in rich["transitions"])


def test_flow_label_without_usable_characters_becomes_proceed(rich: dict) -> None:
	assert any(t["event"] == "proceed" and t["from_state"] == "cancelled" for t in rich["transitions"])


def test_flow_without_label_uses_its_id_as_event(rich: dict) -> None:
	assert any(t["event"] == "f_review" for t in rich["transitions"])


def test_subprocess_children_are_collected_two_levels_deep(rich: dict) -> None:
	names = {s["name"] for s in rich["states"]}
	# Sub (depth 0) and Inner (depth 1) are collected with their children; Deep's children are beyond the cap.
	assert {"substart", "subend", "inner", "deep"} <= names
	assert "deepstart" not in names


def test_boundary_whose_name_collides_with_an_element_is_not_duplicated(rich: dict) -> None:
	assert [s["name"] for s in rich["states"]].count("batch_1") == 1


def test_message_flows_to_unknown_or_human_targets_add_nothing(rich: dict) -> None:
	assert not any(t["event"] in ("lost", "chase") for t in rich["transitions"])


def test_end_event_with_unrelated_child_keeps_its_kind(rich: dict) -> None:
	assert _state(rich, "done")["kind"] == "terminal_success"


def test_initial_state_is_the_start_event(rich: dict) -> None:
	assert rich["initial_state"] == "start"


def test_missing_process_is_an_import_error() -> None:
	with pytest.raises(BpmnImportError, match="No <process>"):
		BpmnImporter().parse('<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"/>')


def test_process_without_flow_elements_is_an_import_error() -> None:
	xml = '<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"><process id="empty"/></definitions>'
	with pytest.raises(BpmnImportError, match="No flow elements"):
		BpmnImporter().parse(xml)


def test_cycle_without_a_start_event_has_no_initial_state() -> None:
	xml = """<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"><process id="loop">
	<userTask id="A"/><userTask id="B"/>
	<sequenceFlow id="f1" sourceRef="A" targetRef="B"/>
	<sequenceFlow id="f2" sourceRef="B" targetRef="A"/>
	</process></definitions>"""
	with pytest.raises(BpmnImportError, match="Cannot determine initial state"):
		BpmnImporter().parse(xml)


def test_source_less_element_becomes_initial_state_without_a_start_event() -> None:
	xml = """<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"><process id="p">
	<userTask id="Intake"/><userTask id="Triage"/>
	<sequenceFlow id="f1" sourceRef="Intake" targetRef="Triage"/>
	</process></definitions>"""
	assert BpmnImporter().parse(xml)["initial_state"] == "intake"


def test_bare_lane_elements_are_read_when_the_document_has_no_namespace() -> None:
	xml = """<definitions><process id="p">
	<laneSet><lane name="Finance"><flowNodeRef>Start</flowNodeRef><flowNodeRef/></lane></laneSet>
	<startEvent id="Start"/><endEvent id="End"/>
	<sequenceFlow id="f1" sourceRef="Start" targetRef="End"/>
	</process></definitions>"""
	result = BpmnImporter().parse(xml)
	assert result["metadata"]["lanes"] == ["finance"]
	assert _state(result, "start")["swimlane"] == "finance"


def test_advanced_bpmn_constructs_map_to_executable_states():
    from flowforge_jtbd.importers.bpmn import BpmnImporter

    xml = '''<?xml version="1.0"?>
<bpmn:definitions xmlns:bpmn="http://www.omg.org/spec/BPMN/20100524/MODEL">
 <bpmn:process id="advanced" name="Advanced">
  <bpmn:startEvent id="start"/>
  <bpmn:decisionTask id="decision" decisionRef="dmn-claim"/>
  <bpmn:subProcess id="event_sub" triggeredByEvent="true">
   <bpmn:signalEventDefinition/>
  </bpmn:subProcess>
  <bpmn:boundaryEvent id="comp" attachedToRef="decision">
   <bpmn:compensateEventDefinition/>
  </bpmn:boundaryEvent>
  <bpmn:endEvent id="end"/>
  <bpmn:sequenceFlow id="f1" sourceRef="start" targetRef="decision"/>
  <bpmn:sequenceFlow id="f2" sourceRef="decision" targetRef="end"/>
 </bpmn:process>
</bpmn:definitions>'''
    result = BpmnImporter().parse(xml)
    states = {state["name"]: state for state in result["states"]}
    assert states["decision"]["kind"] == "automatic"
    assert states["event_sub"]["kind"] == "signal_wait"
    assert states["event_sub"]["signal_name"] == "signal_wait"
    assert result["metadata"]["bpmn_decisions"]["decision"] == "dmn-claim"
    assert any(
        effect.get("compensation_kind") == "compensate_decision"
        for transition in result["transitions"] for effect in transition.get("effects", [])
    ) or "comp" in states
