# LedgerLint internal contracts (v1)

Shared by the engine, API and web UI. Money is **integer cents** everywhere. Dates are ISO `YYYY-MM-DD` strings or `null`.

## Architecture

- No database and no server-side storage. The whole session lives in an opaque **state token** held by the browser
  (`base64url(zlib(json)) + "." + hmac_sha256_hex`). Every API call sends the token and gets a new one back.
  The server verifies the HMAC (secret `LEDGERLINT_STATE_SECRET`), so a tampered or foreign token is rejected (HTTP 403).
- Python FastAPI app at `api/index.py` (Vercel Python function); all routes are under `/api/*`.
- Static web app (Vite + React + TS) built to `web/dist`, served by Vercel (or by FastAPI locally).

## Canonical snapshot

`snapshot = {accounts, lines, tb, bank, parties, bills}`, each a dict `rid -> record`.
`rid` is stable: `"{sheet_id}:r{row_index}"` (row index is 0-based in the source sheet), or `"derived:{...}"` for records
added from evidence by an approved change. Every record has `status` (`active` | `excluded` | `quarantined`),
`status_reason` (str), `src` (list of `{file_id, sheet_id, row}`).

| type | fields |
|---|---|
| account | account_id, name, category (`Asset`/`Liability`/`Equity`/`Revenue`/`Expense`/null), category_raw, subtype, parent_id, active (bool) |
| line | line_id, journal_id, date, date_raw, account_id, debit (cents, >=0), credit (cents, >=0), description, party, currency |
| tb | account_id, account_name, opening (cents or null, debit-positive), closing (cents, debit-positive) |
| bank | bank_txn_id, date, amount (cents; deposit +, withdrawal −), description, reference |
| party | party_id, name, party_type |
| bill | doc_id, party, date, due_date, total (cents), status_doc, description |

Only `status == "active"` records participate in rules and exports. Excluded/quarantined records stay in the snapshot
(record conservation) and are reported.

## Finding

```json
{"id": "F-1a2b3c4d", "rule_id": "J01", "title": "...", "severity": "critical|high|medium|low|info",
 "group": "Parsing|Identity|Relationships|Journals|Period|Reconciliation|Anomalies|Destination|Data safety",
 "message": "...", "affected": ["rid", ...], "amount_cents": 1250000 | null,
 "evidence": [{"rid": "...", "file": "gl.xlsx", "sheet": "GL", "row": 12, "field": "debit", "value": "12500.00"}],
 "blocking": true, "investigable": true, "facts": {...},
 "status": "open|auto_fixed|resolved|verified_legitimate|deferred|needs_human|blocked"}
```

## Decision (typed, inspectable)

```json
{"id": "D-...", "type": "INPUT_MAPPING|FINDING_CLASSIFICATION|INVESTIGATION_RESOLUTION|CORRECTION_ACTION|HUMAN_ESCALATION|EXPORT_ELIGIBILITY",
 "ts": "iso", "actor": "system|agent:mapping|agent:investigator|agent:verifier|human", "model": "deterministic|<model id>",
 "input_version": "hash", "subject": "finding id / sheet id / proposal id / export target",
 "outcome": "short machine label", "confidence": 0.0-1.0 | null, "evidence": ["rid", ...],
 "alternatives": ["..."], "policy_verdict": "allowed|requires_approval|blocked|n/a", "reason_codes": ["..."], "summary": "..."}
```

## Change set

```json
{"id": "C-...", "proposal_id": "P-...", "type": "TRIM_ID_WHITESPACE|EXCLUDE_DUPLICATE_REPRESENTATION|ADD_ACCOUNT_FROM_EVIDENCE|SET_LINE_DATE|RECLASSIFY_LINE_ACCOUNT|QUARANTINE_JOURNAL|SET_ACCOUNT_CATEGORY",
 "actor": "system|human", "ts": "iso", "affected": ["rid"], "before": {rid: record|null}, "after": {rid: record},
 "monetary_impact": [{"account_id": "6100", "debit_delta": -1250000, "credit_delta": 0}],
 "approval": {"by": "human|policy:auto", "note": "..."}, "verification": {...}, "undone": false, "undo_of": null}
```

## API (all JSON POST unless noted; body always includes `token` except `/api/health` and `/api/session/*`)

Every successful response: `{"token": "...", "view": View, ...extra}`. Errors: `{"detail": {"code": "...", "message": "..."}}`.

| route | body | extra in response |
|---|---|---|
| GET `/api/health` | – | `{ok, ai: {available, provider, models}, signing: "env"|"dev"}` |
| `/api/session/new` | `{}` | |
| `/api/session/demo` | `{}` | loads synthetic fixtures + proposes mappings |
| `/api/files` (multipart) | fields `token`, files `files` | |
| `/api/files/remove` | `{token, file_id}` | |
| `/api/settings` | `{token, settings: {period_start, period_end, currency, entity, ai_consent}}` | |
| `/api/mapping/propose` | `{token, sheet_ids?: [...]}` | |
| `/api/mapping/update` | `{token, sheet_id, recipe}` | |
| `/api/mapping/commit` | `{token}` | runs inspection + auto-safe fixes |
| `/api/investigate` | `{token, finding_ids?: [...]}` | |
| `/api/proposals/create` | `{token, finding_id, option_id, params?: {...}}` | `{proposal_id}` |
| `/api/proposals/approve` | `{token, proposal_id, note?, override_reason?}` | 409 `STALE_APPROVAL`, 403 `BLOCKED_BY_POLICY` |
| `/api/proposals/reject` | `{token, proposal_id, note?}` | |
| `/api/findings/defer` | `{token, finding_id, note}` | |
| `/api/changes/undo` | `{token, change_id}` | |
| `/api/destination/qbo` | `{token, date_format?, account_overrides?: {account_id: {type, detail}}}` | |
| `/api/destination/custom/template` (multipart) | `token`, `file` or `columns` (JSON list), `name` | |
| `/api/destination/custom/recipe` | `{token, recipe}` | `{preview}` |
| `/api/export` | `{token, target: "qbo"|"generic"|"custom", mode: "ready"|"draft"}` | `{filename, zip_b64, manifest}` |
| `/api/lineage` | `{token, rid}` | `{lineage}` |
| `/api/view` | `{token}` | |

### Recipe (input mapping)

```json
{"record_type": "journal_line", "header_row": 0, "field_map": {"POST_DT": "date", "GL_REF": "account_id"},
 "ignored": {"Notes": "free text not needed"}, "date_format": "YYYY-MM-DD|DD/MM/YYYY|MM/DD/YYYY|...|NATIVE",
 "sign_convention": "debit_credit_columns|positive_is_debit|positive_is_credit|deposit_positive|withdrawal_positive|null",
 "currency": "CAD", "confirmed": true, "source": "deterministic|agent:mapping|human",
 "confidence": {"POST_DT": 0.97}, "questions": ["..."]}
```

## View (what the UI renders)

```ts
type View = {
  session_id: string; stage: "empty"|"uploaded"|"mapped"|"inspected"|"review"|"reconciled"|"exported";
  demo: boolean; created: string;
  ai: { mode: "live"|"deterministic"; available: boolean; consent: boolean; models: Record<string,string>; note: string };
  settings: { period_start: string|null; period_end: string|null; currency: string; entity: string };
  files: { file_id: string; name: string; sha256: string; kind: "csv"|"xlsx"; size: number;
    sheets: { sheet_id: string; name: string; header_row: number; headers: string[]; n_rows: number;
      row_classes: Record<string, number>; sample: string[][]; notes: {row:number;col:number;code:string;message:string}[];
      duplicate_headers: string[];
      recipe: Recipe|null; proposal: MappingProposal|null; validation: MappingValidation|null }[] }[];
  conservation: { source_rows: number; by_class: Record<string, number>; data_rows: number; canonical: number; quarantined_rows: number; unaccounted: number };
  health: { checks_executed: number; rules_total: number; not_applicable: string[];
    by_status: Record<string, number>; by_severity: Record<string, number>; by_group: Record<string, number> };
  findings: Finding[];
  investigations: Record<string, Investigation>;
  proposals: Proposal[]; changes: ChangeSet[]; decisions: Decision[]; audit: AuditEvent[];
  reconciliation: Reconciliation|null;
  export_readiness: Record<"qbo"|"generic"|"custom", { status: "ready"|"draft_only"|"unavailable"; blockers: string[]; warnings: string[]; label: string }>;
  qbo: { date_format: string; accounts: { account_id: string; name: string; full_name: string; type: string|null; detail: string|null; provenance: "official_ca_sample"|"profile_default"|"user"|"missing" }[]; type_options: {type: string; details: string[]; provenance: string}[] };
  custom: { name: string; columns: {name: string; required: boolean; sample: string}[]; template_hash: string; recipe: CustomRecipe|null } | null;
  rules: { id: string; group: string; title: string; basis: string; basis_type: "principle"|"standard"|"data_contract"|"heuristic"|"destination"; source: string; severity: string }[];
  exports: { id: string; target: string; mode: string; ts: string; filename: string; files: string[] }[];
}
type MappingProposal = { record_type: string; record_type_confidence: number; field_map: Record<string,string>; confidence: Record<string,number>;
  date_format_candidates: string[]; needs: string[]; source: string; agent: { mode: string; model: string; notes: string; agreed_with_deterministic: boolean|null } | null };
type MappingValidation = { ok: boolean; missing_required: string[]; errors: string[]; warnings: string[]; parse_rates: Record<string, number>; preview: {raw: Record<string,string>; normalized: Record<string, any>}[] };
type Investigation = { finding_id: string; mode: "live"|"deterministic"|"fallback"; model: string; classification: string; summary: string;
  checks: {tool: string; args: any; result: string; evidence: string[]}[]; alternatives_considered: string[]; missing_evidence: string[];
  options: {option_id: string; action: string; label: string; description: string; risk: "low"|"medium"|"high"|"forbidden"; requires_approval: boolean; params: any; params_schema?: any}[];
  recommended_option: string|null; confidence: number; agreement: boolean|null; error: string|null; duration_ms: number; model_calls: number };
type Proposal = { id: string; finding_id: string|null; type: string; label: string; params: any; actor: string; status: "proposed"|"applied"|"rejected"|"blocked"|"stale";
  risk: string; requires_approval: boolean; input_version: string; simulation: { monetary_impact: any[]; new_findings: string[]; resolved_findings: string[] };
  verification: { deterministic: {verdict: "pass"|"fail"; reasons: string[]}; agent: {verdict: "pass"|"fail"|"escalate"|"unavailable"; reasons: string[]; model: string} | null; final: "pass"|"fail"|"escalate" };
  policy: { verdict: "allowed"|"requires_approval"|"blocked"; reasons: string[] }; created: string };
type Reconciliation = { baseline_vs_current: { rows: {account_id: string; name: string; category: string|null; base_debit: number; base_credit: number; cur_debit: number; cur_credit: number; delta: number; explained_by: string[]}[];
    by_category: {category: string; base: number; current: number; delta: number}[]; net_income: {base: number; current: number};
    unexplained_variance: number; explained_changes: number };
  tb_comparison: { available: boolean; rows: {account_id: string; gl_net: number; tb_closing: number|null; diff: number; status: "match"|"mismatch"|"no_tb"|"tb_only"}[]; matched: number; mismatched: number };
  bank: { available: boolean; cash_accounts: string[]; matched: number; unmatched_bank: number; unmatched_gl: number };
  scope: { included_journals: number; withheld_journals: number; withheld_debit: number; withheld_credit: number; withheld_reasons: Record<string,string> };
  checks: {name: string; status: "passed"|"failed"|"not_applicable"|"not_tested"|"unverified"; detail: string}[];
  last_export_reparse: { target: string; status: "passed"|"failed"; detail: string; per_account_mismatches: number } | null };
```

## v1.1 clarifications (as implemented)

- **Errors:** `{"detail": {"code", "message", ...}}`. Token problems: `BAD_TOKEN` (403) and `TOKEN_EXPIRED` (401). `BLOCKED_BY_POLICY`, `STALE_APPROVAL` and `EXPORT_BLOCKED` responses also carry the updated `token` and `view`, because the refusal itself is recorded in the decision log.
- **Row numbers:** `finding.evidence[].row` is 1-based (spreadsheet row). `sheet.header_row` and `notes[].row` are 0-based.
- **Custom recipe (UI shape):** `{columns: {<template column>: {op, args, required, confirmed?}}}`, with ops `field|constant|date|amount|concat|enum|blank`. For `amount`, `args = {field: debit|credit|amount, sign: as_is|debit_positive|credit_positive|abs}`. The server converts this to an ordered list and validates it against the template, and `view.custom.recipe` returns the same dict shape.
- **Audit event:** `{ts, actor, action, event, detail, summary}`.
- **`params_schema`:** `{key: {type: enum|date|account|text, enum?, format?, required}}`.
- **`view.health` / `view.conservation`** are `null` until the mapping is committed. Sheets with `record_type: "ignore"` are committable; their data rows are counted in conservation.
- **`/api/lineage`** returns `{lineage}` only and does not change the session.
- **Session token:** the baseline and current snapshots are not stored. They are re-derived from the source files, the confirmed recipes and the change log on every request, and this is checked when the token is sealed.
