/** BPMN fidelity check (M4 U4-13). */

export interface FidelityResult {
  ok: boolean;
  unsupported: string[];
}

export function checkFidelity(bpmnXml: string): FidelityResult {
  const unsupported: string[] = [];
  if (bpmnXml.includes("bpmn:subProcess")) unsupported.push("subProcess");
  if (bpmnXml.includes("bpmn:callActivity")) unsupported.push("callActivity");
  return { ok: unsupported.length === 0, unsupported };
}
