# Decision map

Every consequential step writes a typed **Decision**: `id, type, ts, actor, model, input_version, subject, outcome, confidence, evidence[], alternatives[], policy_verdict, reason_codes[], summary`. Decisions appear in the UI (Exceptions → decision log), in `reports/decisions.json` inside every export ZIP, and in the session view.

| Decision | Who decides | Inputs | Possible outcomes | Policy |
|---|---|---|---|---|
| **INPUT_MAPPING** | deterministic matcher, plus the mapping agent when allowed; a person confirms | headers, redacted value shapes, parse rates | `auto_confirmed`, `needs_confirmation`, `confirmed`, `invalid` | Auto-confirms only when every confidence is ≥ 0.95 and nothing is ambiguous. Signed amounts and ambiguous dates always need a person. If the agent and matcher disagree, the confidence is capped at 0.7. |
| **FINDING_CLASSIFICATION** | deterministic rules | canonical records | `<severity>[/blocking]` | Each rule cites its source and basis type. A rule whose inputs are missing reports *not applicable*, never passed. |
| **INVESTIGATION_RESOLUTION** | investigator agent (live) or playbook (deterministic) | finding, rule metadata, read-only tool results | VERIFIED_LEGITIMATE, SAFE_REPRESENTATION_FIX, EVIDENCE_SUPPORTS_FIX, NEEDS_HUMAN_JUDGMENT, BLOCKED_BY_INVARIANT, EXPLAINED_BY_RELATED_FINDING, INSUFFICIENT_EVIDENCE | The more conservative of agent and playbook wins, and disagreement escalates. The agent may only recommend non-forbidden options from the playbook. Malformed output, timeouts or a run past the 50 s budget fall back to the playbook, and no record changes. |
| **HUMAN_ESCALATION** | system → person | investigation | `escalated`, `deferred`, `evidence_requested` | Deferred blocking findings still block a ready export and stay in the exception report. |
| **CORRECTION_ACTION** | person (approve/reject/undo); the system only for allowlisted auto-fixes | typed proposal, simulation, deterministic and agent verification | `proposed:*`, `applied`, `rejected`, `stale`, `approval_blocked`, `auto_applied`, `undone`, `destination_type_set`, `recipe_approved` | Agents never write. Forbidden types (CHANGE_AMOUNT, ADD_BALANCING_LINE, DELETE_RECORD) are blocked even with approval. A deterministic verification failure cannot be overridden. An agent-verifier objection needs a written override reason. A changed input version means STALE_APPROVAL. |
| **EXPORT_ELIGIBILITY** | system | readiness (blockers, destination constraints, re-parse) | `exported_ready`, `exported_draft`, `ready_refused` | A ready export needs zero blockers and a passing re-parse. A draft is always allowed, prefixed `DRAFT_` and marked in the manifest. |

## Change types (`engine/policy.py`)

| Type | Money? | Who may apply |
|---|---|---|
| TRIM_ID_WHITESPACE | no | system (allowlisted, confidence ≥ 0.95), undoable |
| EXCLUDE_DUPLICATE_REPRESENTATION | yes (removes a duplicate *representation* only; identity is proven by matching content and line identity) | person |
| ADD_ACCOUNT_FROM_EVIDENCE | no (adds a chart entry backed by trial-balance evidence) | person |
| SET_JOURNAL_DATE | yes (period effect) | person only |
| RECLASSIFY_LINE_ACCOUNT | yes (totals unchanged, accounts move) | person only |
| QUARANTINE_JOURNAL | yes (withheld from export, kept and disclosed) | person |
| SET_ACCOUNT_CATEGORY | classification | person |
| ACCEPT_AS_RECORDED | no (attestation with note) | person |
| CHANGE_AMOUNT / ADD_BALANCING_LINE / DELETE_RECORD | — | **nobody** |

## Stage invalidation

Uploading or removing a file, or changing a committed mapping, clears the snapshots, findings, investigations, proposals and applied changes downstream. The audit trail records how many approvals were invalidated and why. Changing settings re-runs the rules. Undo applies the exact inverse, refuses to run if the records have changed since, and re-runs the rules.
