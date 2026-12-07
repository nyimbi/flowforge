/** SKOS glossary parsing and collision-safe annotation (U32). */

export interface GlossaryTerm {
  id: string;
  preferredLabel: string;
  altLabels: string[];
  definition: string;
  broader: string[];
}

const SKOS = "http://www.w3.org/2004/02/skos/core#";

/** Parse a small SKOS RDF/XML document without an external RDF library. */
export function parseSkos(xml: string): GlossaryTerm[] {
  const terms: GlossaryTerm[] = [];
  for (const match of xml.matchAll(/<skos:Concept[^>]*rdf:about="([^"]+)"[^>]*>([\s\S]*?)<\/skos:Concept>/g)) {
    const [, id, body] = match;
    const label = body.match(/<skos:prefLabel[^>]*>([^<]+)<\/skos:prefLabel>/)?.[1] ?? id;
    const definition = body.match(/<skos:definition[^>]*>([^<]+)<\/skos:definition>/)?.[1] ?? "";
    const altLabels = [...body.matchAll(/<skos:altLabel[^>]*>([^<]+)<\/skos:altLabel>/g)].map((m) => m[1]);
    const broader = [...body.matchAll(new RegExp(`<skos:broader[^>]*rdf:resource="${SKOS.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}([^"]+)"`, "g"))].map((m) => m[1]);
    terms.push({ id, preferredLabel: label, altLabels, definition, broader });
  }
  return terms;
}

export interface GlossaryMatch {
  text: string;
  terms: GlossaryTerm[];
}

/** Find glossary labels mentioned in text; ambiguous labels return all terms. */
export function annotate(text: string, terms: GlossaryTerm[]): GlossaryMatch[] {
  const index = new Map<string, GlossaryTerm[]>();
  for (const term of terms) {
    for (const label of [term.preferredLabel, ...term.altLabels]) {
      const key = label.toLowerCase();
      index.set(key, [...(index.get(key) ?? []), term]);
    }
  }
  const matches: GlossaryMatch[] = [];
  for (const [label, candidates] of index) {
    if (text.toLowerCase().includes(label)) {
      matches.push({ text: label, terms: candidates });
    }
  }
  return matches.sort((a, b) => a.text.localeCompare(b.text));
}

/** Resolve a three-way collision: no automatic canonical choice. */
export function resolveCollision(matches: GlossaryMatch[], chosenId: string | undefined,
                                 choices: Record<string, string>): Record<string, string> {
  const next = { ...choices };
  for (const match of matches) {
    if (match.terms.length > 1 && chosenId && match.terms.some((term) => term.id === chosenId)) {
      next[match.text] = chosenId;
    }
  }
  return next;
}
