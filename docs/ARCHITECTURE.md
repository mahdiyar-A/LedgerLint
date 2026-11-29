# How LedgerLint works

This is the detailed reference. The [README](../README.md) has the short version.

## What it does

1. **Import:** CSV and XLSX through one engine. It handles BOMs, delimiters, title rows, total rows and multiple sheets, uses cached formula values, and rejects macros, zip bombs and path traversal. Every file is fingerprinted with SHA-256 and every row is classified.
2. **Map:** a deterministic matcher, plus an optional mapping agent that sees only redacted value shapes. A mapping auto-confirms only when every column scores ≥ 0.95 and nothing is ambiguous. Signed amounts and ambiguous date formats are always confirmed by a person. Unseen schemas are resolved in the UI.
3. **Inspect:** 44 deterministic rules, each citing a source: double-entry, trial balance, normal balance, PCAOB AS 2401.61, ISA 520, Benford, OWASP CSV injection and the QBO Canada profile. See [RULES.md](RULES.md). Record conservation proves every source row is accounted for.
4. **Investigate:** an investigator agent runs a bounded, read-only tool loop (≤ 6 tool calls, 2 repair attempts). It works on one finding at a time and can only recommend options the policy allows. A deterministic playbook always runs too. When they disagree, the more conservative result wins and the finding goes to a person.
5. **Correct:** typed change proposals are simulated, then checked by an **independent verifier** that never sees the investigator's reasoning. A person approves each one. Amount edits, balancing lines and record deletion are forbidden **even with approval**. Every change can be undone exactly. Approving a proposal whose records changed after it was verified is refused as a stale approval.
6. **Reconcile:** baseline + approved changes = current, per account, for debits and credits separately. The ledger is compared with the trial balance and with bank evidence. Withheld scope is disclosed, never plugged.
7. **Export:** QBO Canada (COA + journal entries), generic canonical CSVs, or a custom template driven by a declarative recipe with no code and no eval. A ready export is refused while blockers remain. A clearly marked `DRAFT_` export is always available. Every export is re-parsed and compared with the ledger, and the ZIP carries a manifest, the exception report, the change log, the decision log and the reconciliation.

Six typed decisions are logged with evidence, actor, model, policy verdict and input version: INPUT_MAPPING, FINDING_CLASSIFICATION, INVESTIGATION_RESOLUTION, CORRECTION_ACTION, HUMAN_ESCALATION and EXPORT_ELIGIBILITY. See [DECISION_MAP.md](DECISION_MAP.md).

## Architecture

```
web/            Vite + React + TypeScript UI (static, served from web/dist)
api/index.py    FastAPI app — Vercel Python function; every route is /api/*
engine/         intake, mapping, rules, policy, reconcile, session orchestrator, seal (tokens)
engine/agents/  provider adapter, mapping agent, investigator (+ read-only tools), verifier
engine/destinations/  QBO Canada, generic, custom template, ZIP packaging
fixtures/       generate.py → synthetic demo + unseen-schema variant + truth.json
tests/          pytest: 18-case acceptance matrix + rules, intake, verifier, adapters
```

**No database.** The whole session (files, recipes, decisions, changes, audit) travels in an HMAC-signed, compressed token that the browser holds in `sessionStorage`. The canonical snapshots are re-derived from the source files and the change log on each request, and that derivation is checked at seal time. Tampered or foreign tokens are rejected (`BAD_TOKEN`) and tokens expire after 24 hours. Nothing is stored on the server. Reset clears the tab.

**Agents can never write.** All writes go through `engine/policy.py`. Agents may only propose. The only change the system applies without a person is trimming whitespace around an ID, at confidence ≥ 0.95, and it can be undone.

## Run locally

```bash
pip install -r requirements-dev.txt
(cd web && npm ci && npm run build)
cp .env.example .env              # optional: set keys; without them everything runs deterministically
uvicorn api.index:app --port 8000 # serves the API and the built UI at http://127.0.0.1:8000
pytest -q                         # 80 tests
```

For UI development, run `npm run dev` in `web/`. It proxies `/api` to port 8000.

## Deploy to Vercel

1. Import the GitHub repo in Vercel. `vercel.json` already sets the build (`web` → `web/dist`), the Python function (`api/index.py`, 60 s max duration, bundles `engine/` and `fixtures/`) and the `/api/*` rewrite.
2. Under **Project → Settings → Environment Variables**, set:
   - `LEDGERLINT_STATE_SECRET`: required. Use a long random string: `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
   - For live AI, set **either** `ANTHROPIC_API_KEY` **or** `OPENROUTER_API_KEY` (any OpenAI-compatible endpoint works through `OPENAI_COMPAT_BASE_URL`). Per-role model overrides are listed in `.env.example`.
3. Deploy, then open `/api/health`. It reports whether AI is available and whether the signing secret comes from the environment (`"signing": "env"`).

Limits come from serverless request bodies: 4 MB per file, 12 files, 20,000 rows per sheet. The session token stays around 100 KB for the full-year demo.

## Status details

- **Live AI** was run end to end on the production site on 2026-11-29 (results in [TEST_REPORT.md](TEST_REPORT.md)). The automated tests use scripted fake providers and mocked transports so they are repeatable. The UI labels which mode is running.
- **QuickBooks import is not tested.** The QBO Canada profile is checked against Intuit's published documentation and sample files only. LedgerLint re-parses its own output, but no file has been imported into a real QBO company. The label says "documentation-validated; external import not tested".
- A/R and A/P journals are withheld from the ready QBO export, because counterparty-name mapping is untested. They are included in the generic export and disclosed in the manifest.
- The custom destination is template-validated. Compatibility with the target importer is unverified.
- Stateless tokens mean a browser holds its own history. Replaying an older token returns that older state. This is by design: there is no server-side store.

Full results are in [TEST_REPORT.md](TEST_REPORT.md). The data contract is in [CONTRACTS.md](CONTRACTS.md).

## Privacy

The public demo uses synthetic data only. Do not upload confidential data. AI agents receive redacted value shapes (mapping) or bounded, pseudonymised evidence (investigation and verification), and only after the user allows AI for the session.
