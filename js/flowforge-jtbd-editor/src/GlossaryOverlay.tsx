/** Glossary overlay with collision choices (U32). */

import { useState, type JSX } from "react";

import { annotate, resolveCollision, type GlossaryTerm } from "./glossary.js";

export interface GlossaryOverlayProps {
  text: string;
  terms: GlossaryTerm[];
  choices?: Record<string, string>;
  onChoose?: (label: string, termId: string) => void;
}

export function GlossaryOverlay({
  text,
  terms,
  choices = {},
  onChoose,
}: GlossaryOverlayProps): JSX.Element {
  const [selected, setSelected] = useState<Record<string, string>>(choices);
  const matches = annotate(text, terms);

  return (
    <aside aria-label="Glossary">
      <h3>Glossary</h3>
      {matches.length === 0 ? <p>No glossary terms found.</p> : null}
      <ul>
        {matches.map((match) => (
          <li key={match.text}>
            {match.terms.length === 1 ? (
              <>
                <strong>{match.terms[0].preferredLabel}</strong>
                <p>{match.terms[0].definition}</p>
              </>
            ) : (
              <>
                <strong>{match.text}</strong>
                <p>Multiple definitions. Choose one:</p>
                <ul>
                  {match.terms.map((term) => (
                    <li key={term.id}>
                      <button
                        type="button"
                        aria-pressed={selected[match.text] === term.id}
                        onClick={() => {
                          const next = resolveCollision([match], term.id, selected);
                          setSelected(next);
                          onChoose?.(match.text, term.id);
                        }}
                      >
                        {term.preferredLabel}
                      </button>
                      <span>{term.definition}</span>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </li>
        ))}
      </ul>
    </aside>
  );
}
