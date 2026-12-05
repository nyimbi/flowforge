import { useMemo, useState, type JSX } from "react";

import { classifyChange, diffWorkflows, versionAdvice, type ChangeImpact } from "./diff.js";
import type { DiffEntry, WorkflowDef } from "./types.js";

export interface DiffViewerProps {
	before: WorkflowDef;
	after: WorkflowDef;
	/** Undoes one change in the working copy. Omit for a read-only diff. */
	onRevert?: (entry: DiffEntry) => void;
	/** Raises the working copy's version by one. Omit to hide the action. */
	onBumpVersion?: () => void;
}

const IMPACT_STYLE: Record<ChangeImpact, { label: string; color: string }> = {
	breaking: { label: "breaking", color: "#b91c1c" },
	additive: { label: "additive", color: "#166534" },
	cosmetic: { label: "cosmetic", color: "#475569" },
};

const formatValue = (v: unknown): string => {
	if (v === undefined) return "(none)";
	if (typeof v === "string") return v;
	try {
		return JSON.stringify(v);
	} catch {
		return String(v);
	}
};

export const DiffViewer = ({ before, after, onRevert, onBumpVersion }: DiffViewerProps): JSX.Element => {
	const entries = useMemo(() => diffWorkflows(before, after), [before, after]);
	// Accepted is review state for this diff only; it does not change the workflow.
	const [accepted, setAccepted] = useState<Set<number>>(() => new Set());
	const breakingCount = entries.filter((e) => classifyChange(e) === "breaking").length;
	const advice = useMemo(() => versionAdvice(before, after), [before, after]);
	const counts = useMemo(() => {
		const c = { added: 0, removed: 0, modified: 0 };
		for (const e of entries) c[e.kind] += 1;
		return c;
	}, [entries]);

	return (
		<section data-testid="diff-viewer" aria-label="Diff viewer">
			<h4>
				Workflow diff{" "}
				<span data-testid="diff-counts">
					(+{counts.added} −{counts.removed} ~{counts.modified})
				</span>
				{breakingCount > 0 ? (
					<span data-testid="diff-breaking-count" style={{ color: IMPACT_STYLE.breaking.color, marginLeft: 8 }}>
						{breakingCount} breaking
					</span>
				) : null}
			</h4>
			{advice.message ? (
				<p role="status" data-testid="diff-version-advice" style={{ color: advice.breaking > 0 ? "#b91c1c" : "#92400e", fontSize: 13 }}>
					{advice.message}
					{onBumpVersion ? (
						<button type="button" data-testid="diff-bump-version" onClick={onBumpVersion} style={{ marginLeft: 8, fontSize: 12 }}>
							Bump version
						</button>
					) : null}
				</p>
			) : null}
			{entries.length === 0 ? (
				<p data-testid="diff-empty">No differences.</p>
			) : (
				<ul>
					{entries.map((entry, idx) => (
						<li
							key={idx}
							data-testid={`diff-${entry.kind}-${idx}`}
							data-kind={entry.kind}
							data-path={entry.path}
						>
							<strong>{entry.kind}</strong> <code>{entry.path}</code>{" "}
							<span
								data-testid={`diff-impact-${idx}`}
								style={{ color: IMPACT_STYLE[classifyChange(entry)].color, fontSize: 12 }}
							>
								[{IMPACT_STYLE[classifyChange(entry)].label}]
							</span>
							{accepted.has(idx) ? <span data-testid={`diff-accepted-${idx}`}> accepted</span> : null}
							<span style={{ marginLeft: 8 }}>
								<button
									type="button"
									data-testid={`diff-accept-${idx}`}
									aria-pressed={accepted.has(idx)}
									onClick={() =>
										setAccepted((prev) => {
											const next = new Set(prev);
											if (next.has(idx)) next.delete(idx);
											else next.add(idx);
											return next;
										})
									}
									style={{ fontSize: 12 }}
								>
									{accepted.has(idx) ? "Unaccept" : "Accept"}
								</button>
								{onRevert ? (
									<button
										type="button"
										data-testid={`diff-revert-${idx}`}
										onClick={() => onRevert(entry)}
										style={{ fontSize: 12, marginLeft: 4 }}
									>
										Revert
									</button>
								) : null}
							</span>
							{entry.kind === "modified" ? (
								<>
									{" "}
									<span data-testid={`diff-before-${idx}`}>
										{formatValue(entry.before)}
									</span>{" "}
									→{" "}
									<span data-testid={`diff-after-${idx}`}>
										{formatValue(entry.after)}
									</span>
								</>
							) : null}
							{entry.kind === "added" ? (
								<>
									{" "}
									<span data-testid={`diff-after-${idx}`}>
										{formatValue(entry.after)}
									</span>
								</>
							) : null}
							{entry.kind === "removed" ? (
								<>
									{" "}
									<span data-testid={`diff-before-${idx}`}>
										{formatValue(entry.before)}
									</span>
								</>
							) : null}
						</li>
					))}
				</ul>
			)}
		</section>
	);
};
