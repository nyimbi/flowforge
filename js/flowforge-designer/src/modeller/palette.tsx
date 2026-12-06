/** Palette (M4 U4-2). */

export const KINDS = ["manual_review","automatic","parallel_fork","parallel_join","parallel_map","hibernate","timer","signal_wait","subworkflow","terminal_success","terminal_fail"];

export function Palette({ onAdd }: { onAdd: (kind: string) => void }) {
  return (
    <div className="ff-palette">
      {KINDS.map((k) => (
        <button key={k} aria-label={k} onClick={() => onAdd(k)}>
          {k}
        </button>
      ))}
    </div>
  );
}
