// Generated from jtbd-1.0.schema.json — do not edit by hand.
// Run `pnpm gen` to regenerate.

export type Approval = {
  n?: number;
  policy: "1_of_1" | "2_of_2" | "n_of_m" | "authority_tier";
  role: string;
  tier?: number;
} & Approval1;
export type Approval1 =
  | {
      policy?: "n_of_m";
    }
  | {
      policy?: "authority_tier";
    }
  | {
      policy?: "1_of_1";
    }
  | {
      policy?: "2_of_2";
    };

export interface JTBDBundle {
  /**
   * @minItems 1
   */
  jtbds: [Jtbd, ...Jtbd[]];
  project: {
    /**
     * Human and AI-assisted authoring notes for this project.
     */
    annotations?: {
      [k: string]: unknown;
    };
    /**
     * Bundle-level compliance regimes this project must satisfy.
     */
    compliance?: ("GDPR" | "SOX" | "HIPAA" | "PCI-DSS" | "ISO27001" | "SOC2" | "NIST-800-53" | "CCPA")[];
    currencies?: string[];
    /**
     * Bundle-level data sensitivity categories applicable to this project.
     */
    data_sensitivity?: ("PII" | "PHI" | "PCI" | "secrets" | "regulated")[];
    design?: {
      accent?: string;
      density?: "compact" | "comfortable";
      font_family?: string;
      primary?: string;
      radius_scale?: number;
    };
    domain: string;
    frontend?: {
      form_renderer?: "skeleton" | "real";
    };
    frontend_framework?: "nextjs" | "remix" | "vite-react";
    idempotency?: {
      ttl_hours?: number;
    };
    languages?: string[];
    lineage?: {
      retention_years?: number;
    };
    name: string;
    package: string;
    tenancy?: "none" | "single" | "multi";
  };
  shared?: {
    entities?: {}[];
    permissions?: string[];
    roles?: string[];
  };
}
export interface Jtbd {
  actor: Actor;
  /**
   * Human and AI-assisted authoring notes for this JTBD.
   */
  annotations?: {
    [k: string]: unknown;
  };
  approvals?: Approval[];
  /**
   * Compliance regimes this JTBD must satisfy (E-22).
   */
  compliance?: ("GDPR" | "SOX" | "HIPAA" | "PCI-DSS" | "ISO27001" | "SOC2" | "NIST-800-53" | "CCPA")[];
  data_capture?: Field[];
  /**
   * Data sensitivity categories applicable to this JTBD (E-22).
   */
  data_sensitivity?: ("PII" | "PHI" | "PCI" | "secrets" | "regulated")[];
  documents_required?: DocReq[];
  edge_cases?: EdgeCase[];
  id: string;
  metrics?: string[];
  motivation: string;
  notifications?: Notification[];
  outcome: string;
  /**
   * JTBD ids that must be available before this JTBD can run.
   */
  requires?: string[];
  situation: string;
  sla?: {
    breach_seconds?: number;
    warn_pct?: number;
  };
  status?: "draft" | "in_review" | "published" | "deprecated" | "archived";
  /**
   * @minItems 1
   */
  success_criteria: [string, ...string[]];
  title?: string;
  version?: string;
}
export interface Actor {
  department?: string;
  external?: boolean;
  role: string;
}
export interface Field {
  id: string;
  kind:
    | "text"
    | "number"
    | "money"
    | "date"
    | "datetime"
    | "enum"
    | "boolean"
    | "party_ref"
    | "document_ref"
    | "email"
    | "phone"
    | "address"
    | "textarea"
    | "signature"
    | "file";
  label?: string;
  pii: boolean;
  required?: boolean;
  /**
   * Granular sensitivity tags for this field (superset of pii bool, E-22).
   */
  sensitivity?: ("PII" | "PHI" | "PCI" | "secrets" | "regulated")[];
  validation?: {
    [k: string]: unknown;
  };
}
export interface DocReq {
  av_required?: boolean;
  freshness_days?: number;
  kind: string;
  max?: number;
  min?: number;
}
export interface EdgeCase {
  branch_to?: string;
  condition: string;
  handle: "branch" | "reject" | "escalate" | "compensate" | "loop";
  id: string;
}
export interface Notification {
  audience: string;
  channel: "email" | "sms" | "slack" | "webhook" | "in_app" | "mail" | "push";
  /**
   * Domain-specific event name; any non-empty string is accepted.
   */
  trigger: {
    [k: string]: unknown;
  };
}
