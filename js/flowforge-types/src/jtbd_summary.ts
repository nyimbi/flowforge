/**
 * Hand-authored lightweight JTBD projections.
 *
 * Full schema-derived types live in `jtbd.ts`. These compact projections are
 * for listing and JobMap views that do not need the full canonical bundle.
 */

/** Lightweight projection of a JTBD used in listing / JobMap views. */
export interface JtbdSummary {
  id: string;
  title: string;
  actor: { role: string };
  domain: string;
}

/** Minimal bundle envelope used when the full JTBDBundle schema is not needed. */
export interface JtbdBundle {
  project: {
    name: string;
    package: string;
    domain: string;
  };
  jtbds: JtbdSummary[];
}
