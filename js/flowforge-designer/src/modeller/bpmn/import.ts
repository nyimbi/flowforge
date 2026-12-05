/** BPMN import (M4 U4-13). Minimal: extract process name. */

export function parseBpmnName(xml: string): string {
  const m = xml.match(/<bpmn:process[^>]*name="([^"]+)"/);
  return m ? m[1] : "Unnamed";
}
