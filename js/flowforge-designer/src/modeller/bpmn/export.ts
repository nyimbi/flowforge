/** BPMN export (M4 U4-13). Minimal. */

export function toBpmn(name: string): string {
  return `<?xml version="1.0"?><bpmn:definitions><bpmn:process id="p1" name="${name}"/></bpmn:definitions>`;
}
