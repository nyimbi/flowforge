/** Keyboard command map (M4 U4-6). */

export type Command =
  | "add" | "delete" | "undo" | "redo" | "copy" | "paste"
  | "connect" | "move" | "move_fast" | "cancel" | "splice";

export function mapKey(e: { key: string; metaKey?: boolean; ctrlKey?: boolean; shiftKey?: boolean }): Command | null {
  const mod = e.metaKey || e.ctrlKey;
  if (mod && e.key === "z" && !e.shiftKey) return "undo";
  if (mod && e.key === "z" && e.shiftKey) return "redo";
  if (mod && e.key === "c") return "copy";
  if (mod && e.key === "v") return "paste";
  if (e.key === "Delete" || e.key === "Backspace") return "delete";
  if (e.key === "Enter") return "add";
  if (e.key === "Escape") return "cancel";
  if (e.key.toLowerCase() === "c" && !mod) return "connect";
  if (e.key.toLowerCase() === "s" && !mod) return "splice";
  if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
    return e.shiftKey ? "move_fast" : "move";
  }
  return null;
}
