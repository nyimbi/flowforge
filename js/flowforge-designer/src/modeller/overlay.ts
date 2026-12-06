/** Simulation trace overlay (M4 U4-11). Adds step numbers to visited nodes. */

export interface TraceStep {
  from: string;
  to: string;
  event: string;
}

export function overlaySteps(steps: TraceStep[]): Record<string, number> {
  const out: Record<string, number> = {};
  let n = 1;
  for (const step of steps) {
    if (!(step.from in out)) out[step.from] = n++;
    if (!(step.to in out)) out[step.to] = n++;
  }
  return out;
}
