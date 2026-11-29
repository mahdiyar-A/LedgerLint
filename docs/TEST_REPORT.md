# Test report

Run on 2026-11-29 with `pytest -q` (Python 3.13, FastAPI TestClient driving the real HTTP API). **80 passed, 0 failed, 2 skipped** (the two skips are external broken sets that are out of scope by design, see below), in about 87 s. The web UI build (`npm run build`, TypeScript strict) passes.

The automated suite uses scripted fake providers and mocked HTTP transports for the AI paths, so it is repeatable. Real model calls were exercised separately against the live site; see "Live production run".

## Acceptance matrix (`tests/test_matrix.py`): 20 tests covering the 18 cases

| # | Case | Result | What is asserted |
|---|---|---|---|
| 1 | Known schema | pass | 5 sheets auto-map; `Export Notes` proposed as ignore; health and conservation are null before commit; after commit 0 unaccounted rows; every seeded rule in `truth.json` fires |
| 2 | Unseen renamed CSV | pass | different headers, DD/MM/YYYY dates and a signed amount: commit refused until the sign is confirmed; then per-account totals and line count equal the known-schema run exactly |
| 3 | XLSX multi-sheet lineage | pass | a GL line traces source sheet/row → mapping → normalized → export file and row; the lineage call is read-only |
| 4 | Ambiguous date / sign | pass | `01/02/2026`-style dates are ambiguous and need a person; the TB signed balance blocks commit until confirmed |
| 5 | Whitespace ID | pass | `'5100 '` is auto-trimmed by policy (the only auto-fix), with no monetary impact, and undo restores the finding |
| 6 | Conflicting duplicate ID | pass | the same account ID with different names is critical and blocking; conflicting duplicate lines are *not* offered "exclude duplicate" |
| 7 | Legitimate repeated amount | pass | Hydro 418.50 ×2 verified legitimate from bills and bank; no delete option; recurring rent raises nothing |
| 8 | Unbalanced journal | pass | J-1077 is BLOCKED_BY_INVARIANT; the balancing-line attempt gets 403; the ready export gets 403; after quarantine both lines are withheld and no line is added |
| 9 | Duplicate payment without evidence | pass | 12,500 ×2 needs a person, missing evidence is listed, a HUMAN_ESCALATION decision is logged, the forbidden delete is never recommended |
| 10 | Unauthorized monetary edit | pass | the policy matrix (forbidden types, agent actors, system actor); a forbidden proposal is created as blocked, then approval gets 403 and is logged as `approval_blocked`; unknown option gets 404 |
| 11 | Stale approval | pass | two proposals on the same records: after the first is applied, the second gets 409 STALE_APPROVAL |
| 12 | Agent malformed / timeout / slow | pass ×3 | the mapping agent's 503 falls back to deterministic; investigator junk JSON makes 3 attempts then falls back; a connection timeout falls back; a slow agent past the deadline returns in under 10 s; in every case the records are byte-identical |
| 13 | Prompt injection | pass | the memo is flagged A03 and served to tools as `description_untrusted`; a hostile agent claiming "verified" is overruled (NEEDS_HUMAN_JUDGMENT), its forbidden recommendation is dropped, and no records change |
| 14 | Approve + undo | pass | after undo the snapshot is identical to before the approval, open findings are identical, and unexplained variance is 0 before and after |
| 15 | QBO round trip | pass | an independent CSV parse of the export: debits and credits equal the active, non-withheld ledger; every journal balances; J-1077 is quarantined and J-1090/J-1095 are withheld; the re-parse check passes; importer status is "not tested" |
| 16 | Custom unseen template | pass | aliases are proposed; a required unknown column is filled with concat; a sign flip works; the `__class__` field and a `python` op are rejected with 422; the exported amounts net to 0 |
| 17 | Missing destination constraint | pass | Payroll Clearing has no QBO type, so a ready export gets 403 but a `DRAFT_` export works; an invalid type gets 422; once a valid type is set the export is ready |
| 18 | Tampered / foreign / expired token | pass | a modified payload, a wrong secret or garbage gets BAD_TOKEN; another session's proposal ID gets 404; an expired token gets 401 TOKEN_EXPIRED |

## Rules, intake, verifier, adapters (`tests/test_rules_agents.py`): 16 tests

- A clean ledger produces no blocking findings.
- J01, J02, J04, C03, P02, P07, P08, R01, R02, R03, S01, C01, C02 and A04 each fire on purpose-built data.
- Benford is reported as not applicable on small samples.
- CSV-injection neutralisation in reports.
- Macro workbooks and oversized CSVs are rejected.
- The deterministic verifier catches amount edits and cannot be overridden by an agent "pass".
- Live path with scripted agents: agreement is recorded, and an agent-verifier objection needs a written override reason, which is logged as VERIFIER_OVERRIDDEN.
- The OpenAI-compatible adapter runs a tool loop over a mock transport: request shape, `require_parameters`, tool-result threading, and HTTP 500 / bad JSON / bad shape raising ProviderError.
- The Anthropic adapter parses tool_use then a structured answer: request shape, strict tools and `output_config`.
- The investigator context includes the rule source, data conventions, gathered evidence and classification meanings. It excludes forbidden options and the playbook's conclusion, pseudonymises the counterparty, and stays under 12 KB.

## Destinations (`tests/test_destinations.py`): 21 tests

QBO headers exact; parent:child names and ordering; A/R and A/P journals withheld whole; missing-type and duplicate-name blockers; type provenance; date formats; the re-parse detects tampering; generic outputs; template parsing (CSV and XLSX); required, disallowed-op, unconfirmed-constant and order-mismatch errors; deterministic ZIP manifest hashes; report sanitisation.

## Demo dataset accuracy

On the full-year demo (3,109 GL lines), the pipeline raises exactly the 15 seeded scenarios and no others. Benford runs on 3,057 amounts with MAD 0.011, which passes. After the four tour fixes, the human acceptance and the QBO type, the QBO ready export passes the re-parse and unexplained variance is $0.00.

Timing on a cloud container: about 0.6 s per request at this scale (decode token → work → view → re-seal). Commit is about 0.7 s. Investigate in deterministic mode is about 0.6 s. The session token is about 98 KB.

## Browser checks (Playwright, headless Chromium, real API)

- **Guided tour:** all 11 steps clicked through with their actions. The forbidden deletion showed "Blocked by policy". The QBO ZIP downloaded. The only console error was the intended 403.
- **All six screens and the lineage drawer** render.
- At **390 px width** there is no horizontal page scroll.

## External real-world data (`tests/test_external.py`)

Independent sample ledgers from the ZeraBooks General Ledger CSV Spec (CC BY 4.0, copied unchanged under `tests/data/external/zerabooks/` with attribution). They were not written by us and use different column names, an opening trial balance and a closing trial balance.

- **Six clean companies** (one quarter each, opening and closing trial balance): every one maps, commits and rolls forward with **no accounting findings**. The only finding is D03 (A/R or A/P lines withheld from the QBO journal import), which is a destination rule, not an error in the books.
- **A partial ledger without opening balances** gives one clear blocking C04 ("opening balances missing") instead of dozens of mismatches.
- **17 deliberately broken sets**: 15 raise the matching LedgerLint rule. GL-003 (a "current asset" class label) and GL-005 (account-number ranges per class) are skipped on purpose: the first is a valid asset, and the second is a convention of that spec rather than an accounting principle.

Before this work the first clean company produced 30 blocking trial-balance mismatches and several false "suspicious" findings, because LedgerLint had no notion of an opening trial balance and mapped `account_name` to a counterparty. Both were fixed, and the six cited rules R06, R07, A07, J06, C04 and P09 were added from accountant cleanup checklists (sources in `docs/RULES.md`).

## Live production run (real models, https://ledgerlint-five.vercel.app)

On 2026-11-29 the guided demo was driven over HTTP against the production deployment from an isolated Vercel Sandbox (`prod_qa.py`), with live models for all three roles. Final run, after the fixes below:

| Step | Result |
|---|---|
| Health | AI available, three roles configured, signing secret from environment |
| Mapping | the mapping agent ran on all seven sheets in parallel; five auto-confirmed; the trial balance (signed balance) and the notes sheet waited for a person, as designed |
| Investigation | 11 findings, **all 11 live** (no fallback), each with 2 model calls (a required read-only tool call, then the answer); 11.1 s wall time, slowest finding 8.0 s |
| Agent vs playbook | 9 agreed, 2 disagreed and were escalated to a person |
| Classifications | NEEDS_HUMAN_JUDGMENT 5, EXPLAINED_BY_RELATED_FINDING 2, SAFE_REPRESENTATION_FIX 1, EVIDENCE_SUPPORTS_FIX 1, BLOCKED_BY_INVARIANT 1, VERIFIED_LEGITIMATE 1 |
| Forbidden deletion | 403 BLOCKED_BY_POLICY |
| Five corrections (I02, R01, P02, J01, A01) | deterministic and live verifier both pass; all approved |
| Export | QBO ZIP 200, 10 files; unexplained variance 0 |
| Decision log | all six types written (17 classification, 11 investigation, 6 escalation, 13 correction, 8 mapping, 1 export) |
| Server logs | 34 model calls logged, no errors or warnings |

### Recorded incorrect decisions (and what changed)

1. **The mapping agent blocked a correct mapping.** In the first live run the agent mapped every column exactly as the deterministic matcher did, but reported its own confidence below 0.95 on several columns. That dropped the sheet below the 0.95 auto-confirm threshold, so commit was refused with "Several sheets need a person" on data that was correct. The agent's self-reported number is a routing hint, not evidence. Fix (`engine/agents/mapping_agent.py`): when the agent and the matcher agree exactly, the matcher's evidence-based confidence is kept; when they disagree, confidence is still capped at 0.7. Covered by `test_12b_mapping_agent_agreement_auto_confirms_and_disagreement_asks`.
2. **The investigator answered without looking.** In the same run the investigator returned conclusions with one model call and no tool calls, so its "evidence" was only the finding text. Nothing unsafe happened (the more conservative playbook result won), but it was not an investigation. Fix (`engine/agents/provider.py`): the first turn requires a tool call. The final run above shows 2 model calls per finding.

## Not tested (honest gaps)

- **Real QuickBooks import.** Output is validated against Intuit documentation and samples, plus our own re-parse. No live QuickBooks company was used.
- **Model variability.** One full live run is recorded above. Results can differ between runs; the conservative merge and the fallbacks are what keep that safe.
- **Load and concurrency** beyond single-user requests. **Accessibility** beyond keyboard focus and labels was not audited.
