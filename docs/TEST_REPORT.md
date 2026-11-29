# Test report

Run on 2026-11-29 with `pytest -q` (Python 3.13, FastAPI TestClient driving the real HTTP API). **57 passed, 0 failed, 0 skipped**, in about 80 s. The web UI build (`npm run build`, TypeScript strict) passes.

No real model was called. The AI paths were tested with scripted fake providers and mocked HTTP transports. See "Not tested" below.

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

## Not tested (honest gaps)

- **Live LLM calls.** No API key was available while this was built. The spec requires "at least one actual live agent investigation". That needs a key set in Vercel (see README) and one run of the guided demo.
- **Real QuickBooks import.** Output is validated against Intuit documentation and samples, plus our own re-parse.
- **Load and concurrency** beyond single-user requests. **Accessibility** beyond keyboard focus and labels was not audited.
