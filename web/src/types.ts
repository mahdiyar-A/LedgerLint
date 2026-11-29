// Mirrors docs/CONTRACTS.md (v1). Money is integer cents everywhere.

export type Severity = "critical" | "high" | "medium" | "low" | "info";
export type FindingStatus =
  | "open" | "auto_fixed" | "resolved" | "verified_legitimate" | "deferred" | "needs_human" | "blocked";

export type Stage = "empty" | "uploaded" | "mapped" | "inspected" | "review" | "reconciled" | "exported";

export type RecordType = "account" | "journal_line" | "trial_balance" | "bank" | "party" | "bill" | "ignore";

export type SignConvention =
  | "debit_credit_columns" | "positive_is_debit" | "positive_is_credit"
  | "deposit_positive" | "withdrawal_positive" | null;

export interface Recipe {
  record_type: RecordType | string;
  header_row: number;
  field_map: Record<string, string>;
  ignored: Record<string, string>;
  date_format: string | null;
  sign_convention: SignConvention | string | null;
  tb_role?: "closing" | "opening" | "interim" | string;
  currency: string;
  confirmed: boolean;
  source: string;
  confidence: Record<string, number>;
  questions: string[];
}

export interface MappingProposal {
  record_type: string;
  record_type_confidence: number;
  field_map: Record<string, string>;
  confidence: Record<string, number>;
  date_format_candidates: string[];
  needs: string[];
  source: string;
  agent: { mode: string; model: string; notes: string; agreed_with_deterministic: boolean | null } | null;
}

export interface MappingValidation {
  ok: boolean;
  missing_required: string[];
  errors: string[];
  warnings: string[];
  parse_rates: Record<string, number>;
  preview: { raw: Record<string, string>; normalized: Record<string, unknown> }[];
}

export interface IntakeNote { row: number; col: number; code: string; message: string }

export interface Sheet {
  sheet_id: string;
  name: string;
  header_row: number;
  headers: string[];
  n_rows: number;
  row_classes: Record<string, number>;
  sample: string[][];
  notes: IntakeNote[];
  duplicate_headers: string[];
  recipe: Recipe | null;
  proposal: MappingProposal | null;
  validation: MappingValidation | null;
}

export interface FileEntry {
  file_id: string;
  name: string;
  sha256: string;
  kind: "csv" | "xlsx";
  size: number;
  sheets: Sheet[];
}

export interface Evidence { rid: string; file?: string; sheet?: string; row?: number; field?: string; value?: string }

export interface Finding {
  id: string;
  rule_id: string;
  title: string;
  severity: Severity;
  group: string;
  message: string;
  affected: string[];
  amount_cents: number | null;
  evidence: Evidence[];
  blocking: boolean;
  investigable: boolean;
  facts: Record<string, unknown>;
  status: FindingStatus;
}

export interface Decision {
  id: string;
  type: string;
  ts: string;
  actor: string;
  model: string;
  input_version: string;
  subject: string;
  outcome: string;
  confidence: number | null;
  evidence: string[];
  alternatives: string[];
  policy_verdict: string;
  reason_codes: string[];
  summary: string;
}

export interface MonetaryImpact { account_id: string; debit_delta: number; credit_delta: number }

export interface ChangeSet {
  id: string;
  proposal_id: string;
  type: string;
  actor: string;
  ts: string;
  affected: string[];
  before: Record<string, unknown>;
  after: Record<string, unknown>;
  monetary_impact: MonetaryImpact[];
  approval: { by: string; note: string } | null;
  verification: unknown;
  undone: boolean;
  undo_of: string | null;
}

/** Not specified in CONTRACTS; rendered generically. */
export interface AuditEvent {
  ts?: string;
  actor?: string;
  event?: string;
  type?: string;
  subject?: string;
  summary?: string;
  message?: string;
  [k: string]: unknown;
}

export interface InvestigationOption {
  option_id: string;
  action: string;
  label: string;
  description: string;
  risk: "low" | "medium" | "high" | "forbidden";
  requires_approval: boolean;
  params: unknown;
  params_schema?: unknown;
}

export interface Investigation {
  finding_id: string;
  mode: "live" | "deterministic" | "fallback";
  model: string;
  classification: string;
  summary: string;
  checks: { tool: string; args: unknown; result: string; evidence: string[] }[];
  alternatives_considered: string[];
  missing_evidence: string[];
  options: InvestigationOption[];
  recommended_option: string | null;
  confidence: number;
  agreement: boolean | null;
  error: string | null;
  duration_ms: number;
  model_calls: number;
}

export interface Proposal {
  id: string;
  finding_id: string | null;
  type: string;
  label: string;
  params: unknown;
  actor: string;
  status: "proposed" | "applied" | "rejected" | "blocked" | "stale";
  risk: string;
  requires_approval: boolean;
  input_version: string;
  simulation: { monetary_impact: MonetaryImpact[]; new_findings: string[]; resolved_findings: string[] };
  verification: {
    deterministic: { verdict: "pass" | "fail"; reasons: string[] };
    agent: { verdict: "pass" | "fail" | "escalate" | "unavailable"; reasons: string[]; model: string } | null;
    final: "pass" | "fail" | "escalate";
  };
  policy: { verdict: "allowed" | "requires_approval" | "blocked"; reasons: string[] };
  created: string;
}

export type CheckStatus = "passed" | "failed" | "not_applicable" | "not_tested" | "unverified";

export interface Reconciliation {
  baseline_vs_current: {
    rows: {
      account_id: string; name: string; category: string | null;
      base_debit: number; base_credit: number; cur_debit: number; cur_credit: number;
      delta: number; explained_by: string[];
    }[];
    by_category: { category: string; base: number; current: number; delta: number }[];
    net_income: { base: number; current: number };
    unexplained_variance: number;
    explained_changes: number;
  };
  tb_comparison: {
    available: boolean;
    rows: { account_id: string; gl_net: number; tb_closing: number | null; diff: number; status: "match" | "mismatch" | "no_tb" | "tb_only" }[];
    matched: number;
    mismatched: number;
  };
  bank: { available: boolean; cash_accounts: string[]; matched: number; unmatched_bank: number; unmatched_gl: number };
  scope: {
    included_journals: number; withheld_journals: number; withheld_debit: number; withheld_credit: number;
    withheld_reasons: Record<string, string>;
  };
  checks: { name: string; status: CheckStatus; detail: string }[];
  last_export_reparse: { target: string; status: "passed" | "failed"; detail: string; per_account_mismatches: number } | null;
}

export type ExportTarget = "qbo" | "generic" | "custom";

export interface ExportReadiness {
  status: "ready" | "draft_only" | "unavailable";
  blockers: string[];
  warnings: string[];
  label: string;
}

export interface QboAccount {
  account_id: string; name: string; full_name: string; type: string | null; detail: string | null;
  provenance: "official_ca_sample" | "profile_default" | "user" | "missing";
}

/** CustomRecipe is not spelled out in CONTRACTS; this is the shape the UI sends. */
export type CustomOp = "field" | "constant" | "date" | "amount" | "concat" | "enum" | "blank";
export interface CustomColumnRule {
  op: CustomOp;
  args: Record<string, unknown>;
  required: boolean;
  confirmed?: boolean;
}
export interface CustomRecipe {
  columns: Record<string, CustomColumnRule>;
  [k: string]: unknown;
}

export interface CustomDestination {
  name: string;
  columns: { name: string; required: boolean; sample: string }[];
  template_hash: string;
  recipe: CustomRecipe | null;
}

export interface RuleInfo {
  id: string; group: string; title: string; basis: string;
  basis_type: "principle" | "standard" | "data_contract" | "heuristic" | "destination";
  source: string; severity: string;
}

export interface ExportRecord { id: string; target: string; mode: string; ts: string; filename: string; files: string[] }

export interface View {
  session_id: string;
  stage: Stage;
  demo: boolean;
  created: string;
  ai: { mode: "live" | "deterministic"; available: boolean; consent: boolean; models: Record<string, string>; note: string };
  settings: { period_start: string | null; period_end: string | null; currency: string; entity: string; ai_consent?: boolean };
  files: FileEntry[];
  conservation: {
    source_rows: number; by_class: Record<string, number>; data_rows: number; canonical: number;
    quarantined_rows: number; unaccounted: number;
  } | null;
  health: {
    checks_executed: number; rules_total: number; not_applicable: string[];
    by_status: Record<string, number>; by_severity: Record<string, number>; by_group: Record<string, number>;
  } | null;
  findings: Finding[];
  investigations: Record<string, Investigation>;
  proposals: Proposal[];
  changes: ChangeSet[];
  decisions: Decision[];
  audit: AuditEvent[];
  reconciliation: Reconciliation | null;
  export_readiness: Partial<Record<ExportTarget, ExportReadiness>>;
  qbo: {
    date_format: string;
    accounts: QboAccount[];
    type_options: { type: string; details: string[]; provenance: string }[];
  } | null;
  custom: CustomDestination | null;
  rules: RuleInfo[];
  exports: ExportRecord[];
}

export interface LineageStage {
  stage: "source" | "normalized" | "mapping" | "change" | "export" | string;
  title: string;
  detail: Record<string, unknown>;
  amount_cents?: number;
  account_id?: string;
}
export interface Lineage { rid: string; stages: LineageStage[] }

export interface ExportManifest { [k: string]: unknown }
