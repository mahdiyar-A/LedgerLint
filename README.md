<div align="center">

<img src="docs/img/profileLL.jpg" width="88" height="88" alt="LedgerLint logo" />

# LedgerLint

**The debugger for your books.**

Find what's wrong in your accounting data, understand why, and fix it safely.

[**Open the live site**](https://ledgerlint-five.vercel.app) · [**Watch Demo Video**](https://www.youtube.com/watch?v=gM5bxRjQbBE) · [How it works](#how-it-works) · [Documentation](#more)

Try the guided demo — no sign-up required.

<br />

<img src="docs/img/landing.png" alt="LedgerLint landing page" width="860" />

</div>

---

## The problem

When a business switches accounting software, cleans up old books, or closes the year, someone has to check that the numbers are right before anything moves. That usually means an accountant going through spreadsheet exports by hand.

The mistakes are real and easy to miss:

- An entry where the money going out doesn't match the money coming in
- A date that doesn't exist, like February 30
- The same payment recorded twice, or two real payments that only *look* like duplicates
- Transactions posted to accounts that don't exist
- Money left sitting in "suspense" or "uncategorized" accounts
- Final balances that don't add up from the starting balances

These hide among thousands of rows. Finding them takes hours or days, and fixing them by hand is risky: one wrong correction can quietly change the totals, and nobody can tell later what was changed or why.

## What LedgerLint does for you

- **Reads your files as they are.** Upload the CSV or Excel exports you already have: accounts, transactions, balances, bank statements, vendors and bills. No reformatting needed.
- **Finds the problems for you.** It runs 44 accounting checks across every row and lists everything that needs attention, most serious first.
- **Explains each problem.** AI agents look up the related transactions, bank payments and bills, then tell you in plain words what happened and what they recommend.
- **Suggests safe fixes.** Each suggested fix is double-checked by a second agent and shows exactly what will change before you decide.
- **Hands you clean files.** When everything checks out, download files ready to import into QuickBooks Online Canada, or into any other system using your own template.

## Why this approach works

- **It catches what people miss.** Every row is checked, every time, and nothing is skipped or dropped.
- **It shows its evidence.** Every finding points to the exact rows behind it, so you can see the proof instead of taking anyone's word for it.
- **Your money never changes without you.** The AI investigates and recommends. Only you can approve a change.
- **It refuses unsafe shortcuts.** Changing amounts, deleting records or forcing a balance to fit is blocked for everyone.
- **When it's unsure, it asks.** Unclear data or missing evidence goes to you instead of being guessed.
- **Every recommendation has a confidence score.** Anything below the bar goes to you.
- **If an AI step fails, nothing changes.** LedgerLint falls back to its rule-based checks.
- **Everything can be undone.** Each change is recorded with who approved it and why, and can be reversed in one click.
- **The totals are proven.** Before you export, LedgerLint shows that the corrected books match the originals, except for the changes you approved.

## Responsible AI by design

- **AI where judgment helps, rules where math matters.** Balances, totals and checks are calculated by fixed rules. AI is used to read unfamiliar files and weigh evidence.
- **AI can read, never write.** Agents only see what they need and can't change a single record.
- **A second opinion on every fix.** An independent agent reviews each proposed change before you see it.
- **People have the final say.** You approve every change that matters and can undo it at any time.
- **Every decision is labeled.** The log shows which decisions were automated and which were made by a person, with the reason and evidence.

## How it works

1. **Upload** your exports. LedgerLint matches the columns and asks about anything unclear.
2. **Review** the list of problems, each with an explanation and the evidence behind it.
3. **Approve** the fixes you agree with. Reject or undo anything you don't.
4. **Export** clean, reconciled files, along with a full record of every change.

## Scope

One company and one currency per run. LedgerLint checks that books are complete and consistent; it isn't tax advice or fraud detection.

## More

[How it works in detail](docs/ARCHITECTURE.md) · [Accounting checks](docs/RULES.md) · [Decision log](docs/DECISION_MAP.md) · [Tests](docs/TEST_REPORT.md)
