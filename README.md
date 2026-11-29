# LedgerLint

**The debugger for your books.**

Before books move to a new system or a period closes, someone has to go through the exports line by line: journals that don't balance, impossible dates, accounts missing from the chart, payments that look duplicated, balances parked in suspense. It's slow, and one wrong "fix" can quietly change the numbers.

LedgerLint does that pass for you. Drop in your exports, and AI agents find what's wrong, explain it with evidence and suggest a fix. You approve what changes. Then you download clean import files.

**Try it:** https://ledgerlint-five.vercel.app (click *Try the guided demo*)
**Demo video:** _coming soon_ <!-- YouTube link -->

![LedgerLint](docs/img/landing.png)

## How it works

1. **Map.** Upload CSV or Excel exports: chart of accounts, general ledger, trial balance, bank, vendors, bills. Columns are matched automatically, and anything ambiguous, like which sign means debit, is asked instead of guessed.
2. **Investigate.** 44 accounting checks flag problems. For each one, an agent pulls the related journals, bank lines and bills, explains what happened, and recommends a fix with a confidence score.
3. **Approve.** A second agent double-checks every fix before you see it. You approve or reject, and can undo anything in one click.
4. **Reconcile & export.** Every dollar between the original and corrected books is accounted for. Export QuickBooks Online Canada files, generic CSVs, or your own template.

## Why you can trust it

- **Agents can read, not write.** Only changes you approve touch your books.
- **Some things are never allowed.** Editing amounts, deleting records or plugging a balance is blocked for everyone.
- **Unsure cases go to you.** Low confidence, missing evidence, or the agent disagreeing with the rules sends the decision to a person.
- **Every decision is on record.** Who decided, why, with what evidence and confidence, all included in the export.
- **Nothing breaks if the AI does.** If a model fails or times out, rule-based checks take over and your data stays untouched.

## Scope

One company and one currency per run. LedgerLint checks that books are complete and internally consistent; it isn't tax advice or fraud detection.

## More

[How it works in detail](docs/ARCHITECTURE.md) · [Accounting rules](docs/RULES.md) · [Decision log](docs/DECISION_MAP.md) · [Tests](docs/TEST_REPORT.md)
