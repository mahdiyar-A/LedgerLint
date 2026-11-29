# LedgerLint

**The debugger for your books.** Drop in messy accounting exports. AI agents find what's wrong and gather the evidence. You approve every fix, then download clean import files.

**Live:** https://ledgerlint-five.vercel.app (click *Try the guided demo*, no sign-up)
**Demo video:** _coming soon_ <!-- YouTube link -->

![LedgerLint landing page](docs/img/landing.png)

## How it works

1. **Map.** Upload CSV or Excel exports: chart of accounts, general ledger, trial balance, bank, vendors, bills. Columns are matched automatically. Anything ambiguous, like which sign means debit, is asked, never guessed.
2. **Investigate.** 44 accounting checks flag problems (unbalanced journals, impossible dates, missing accounts, duplicates). An agent investigates each one using read-only access to the bank lines and bills, and suggests a fix.
3. **Approve.** A second agent double-checks every fix. You approve or reject it, and can undo it in one click.
4. **Reconcile & export.** Every dollar between the original and corrected books is explained. Then export QuickBooks Online Canada files, generic CSVs, or your own template.

## Hackathon requirements

| Requirement | In LedgerLint |
|---|---|
| Agents that act | Mapping, investigator and verifier agents run in a complete upload → fix → export workflow |
| 3+ typed, inspectable decisions | Six decision types, each logged with actor, confidence, evidence and reason ([decision map](docs/DECISION_MAP.md)) |
| Permissions & thresholds | Agents can only read. Mappings auto-confirm only at ≥ 0.95 confidence. Editing amounts, deleting records or plugging a balance is blocked for everyone |
| Human escalation | Uncertain mappings, money changes and agent/rule disagreements go to a person |
| Action tracking & undo | Every change records before/after and who approved it. Undo is exact. Stale approvals are refused |
| Failure handling | Time limits, retries and a rule-based fallback when a model fails; nothing changes on failure |
| Tests | 80 automated tests, including failure cases, public sample ledgers, and a live end-to-end run ([test report](docs/TEST_REPORT.md)) |

## Limits

- One company and one currency at a time.
- QuickBooks files follow Intuit's published templates but haven't been imported into a live company yet.
- It checks that books are internally consistent. It doesn't judge tax treatment or detect fraud.

## More

- [How it works in detail](docs/ARCHITECTURE.md): architecture, running locally, deploying
- [Accounting rules and sources](docs/RULES.md) · [Model choice](docs/MODEL_CHOICE.md) · [Demo dataset](docs/DATASET.md)
