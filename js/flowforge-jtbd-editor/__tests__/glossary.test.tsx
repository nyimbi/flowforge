import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";

import { GlossaryOverlay } from "../src/GlossaryOverlay";
import { annotate, parseSkos, resolveCollision } from "../src/glossary";

afterEach(cleanup);

const skos = `<?xml version="1.0"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:skos="http://www.w3.org/2004/02/skos/core#">
 <skos:Concept rdf:about="claim"><skos:prefLabel>claim</skos:prefLabel>
  <skos:altLabel>case</skos:altLabel><skos:definition>A request for cover</skos:definition>
  <skos:broader rdf:resource="http://www.w3.org/2004/02/skos/core#insurance"/></skos:Concept>
 <skos:Concept rdf:about="other-claim"><skos:prefLabel>claim</skos:prefLabel>
  <skos:definition>Another meaning</skos:definition></skos:Concept>
</rdf:RDF>`;

it("parses SKOS, annotates text and resolves collisions explicitly", () => {
  const terms = parseSkos(skos);
  expect(terms).toHaveLength(2);
  expect(terms[0]?.altLabels).toEqual(["case"]);
  expect(terms[0]?.broader).toEqual(["insurance"]);
  const matches = annotate("File a claim for this case", terms);
  expect(matches.map((m) => m.text)).toEqual(["case", "claim"]);
  expect(matches[1]?.terms).toHaveLength(2);
  expect(resolveCollision([matches[1]!], undefined, {})).toEqual({});
  expect(resolveCollision([matches[1]!], "claim", {})).toEqual({ claim: "claim" });
});

it("shows definitions and requires a choice for collisions", () => {
  const terms = parseSkos(skos);
  let chosen = "";
  render(<GlossaryOverlay text="claim" terms={terms} onChoose={(_, id) => { chosen = id; }} />);
  expect(screen.getByText("Multiple definitions. Choose one:")).toBeTruthy();
  const buttons = screen.getAllByRole("button");
  fireEvent.click(buttons[1]!);
  expect(chosen).toBe("other-claim");
  expect(screen.getByText("A request for cover")).toBeTruthy();
});

it("handles no matches", () => {
  render(<GlossaryOverlay text="nothing here" terms={parseSkos(skos)} />);
  expect(screen.getByText("No glossary terms found.")).toBeTruthy();
});
