# Demo dataset: source and license

## Source

The demo data is **synthetic**. It was created for this project by [`fixtures/generate.py`](../fixtures/generate.py), which uses a fixed random seed, so every run produces byte-identical files. It contains no real company, person, account number or transaction. Vendor and customer names are invented, and employees appear only as pseudonymous IDs (`EMP-01` to `EMP-15`).

**License:** the generated files and the generator are part of this repository and carry its license. No third-party data is included, so no third-party license applies.

### Why not a public dataset?

We looked for an openly licensed accounting sample that covers a chart of accounts, a general ledger, a trial balance, a bank statement and counterparties for the same company and period. We found none with all five. Intuit's QBO sample files are import templates, not books. Public "accounting" datasets on Kaggle and GitHub tend to be single tables (transactions or invoices), use unclear licenses, or come from real people. The demo has to be fully consistent across files, so that the trial balance and bank reconciliation can actually be proved, and it has to contain no personal data. A seeded generator meets both needs and lets the tests assert exact expected outcomes.

## Company profile

*Maple & Pine Studio Inc.* is a fictional 15-person design and consulting studio in Ottawa, Ontario. The books run 2026-01-01 to 2026-12-31 in CAD, cash-basis with year-end accruals.

| File | Contents | Rows |
|---|---|---|
| `01_chart_of_accounts.csv` | 34 accounts with parent/child structure, a leading-zero clearing account and a contra asset | 34 |
| `02_general_ledger.xlsx` | sheet `GL Jan-Dec 2026` (948 journals; 3,109 exported lines, including the seeded duplicate) and an `Export Notes` sheet | 3,109 + 2 |
| `03_trial_balance.csv` | title rows, a single signed `Ending Bal` column and a Total row | 33 accounts |
| `04_bank_chequing.csv` | MM/DD/YYYY dates, separate withdrawal/deposit columns, a running balance and a "Balance forward" row | 909 movements |
| `05_vendors_customers.csv` | 20 vendors and 22 customers | 42 |
| `06_bills.csv` | paid vendor bills | 250 |

The activity follows a normal year for a studio of this size:

- Client receipts with 13% HST.
- Rent, utilities, phone and internet.
- Four SaaS subscriptions.
- Subcontractors, marketing, supplies, couriers, travel, meals, maintenance and training.
- A bookkeeping retainer.
- Quarterly insurance.
- Semi-monthly payroll for 15 employees through a payroll clearing account, with monthly source-deduction remittances.
- Quarterly HST remittances.
- An equipment loan.
- Monthly depreciation.
- Bank fees and interest income.

Variable spend is drawn log-uniformly, so the amounts behave like real transactional data. The Benford first-digit test runs on this data (3,057 amounts ≥ $10) and passes: mean absolute deviation 0.011, below Nigrini's 0.015 nonconformity threshold.

`fixtures/unseen/` holds the **same books in a different schema**: renamed and reordered columns, DD/MM/YYYY dates, and a single signed `Amount` column. It is used only by tests, to show that unseen schemas normalize to exactly the same per-account totals.

## Seeded scenarios (ground truth in `fixtures/truth.json`)

Neither the engine nor the agents ever read `truth.json`; only the tests do. On this dataset the pipeline raises exactly these findings and nothing else.

| Seed | Scenario | Rule | Expected outcome |
|---|---|---|---|
| S1 | unconventional headers (`DOC_NO`, `GL_REF`, `DR_AMT`…) | mapping | auto-mapped with confidence ≥ 0.95 |
| S2 | GL account ID exported as `'5100 '` | I05 | auto-trimmed (the only auto-fix), reversible |
| S3 | J-1023 line 1 exported twice | I02 → J01, C01 | duplicate representation excluded after approval |
| S4 | J-1055 dated 2026-02-30 | P02 | a person supplies the date; the bank suggests 2026-02-27 |
| S5 | account 5700 used 12 times but missing from the chart | R01, R04 | added from trial-balance evidence after approval |
| S6 | J-1077 HST line lost in export | J01, C01 | blocked; no line fabricated; withheld and disclosed |
| S7 | rent of 9,500 every month | none | no finding, no deletion |
| S8 | two Hydro payments of 418.50, five days apart | A01 | verified legitimate (two bills, two bank debits) |
| S9 | two Northwind payments of 12,500 the same day, one bill | A01 | needs a person; deletion is forbidden |
| S10 | ledger vs trial balance on 5500 and 2100 | C01 | explained by S3 and S6 |
| S11 | `Payroll Clearing` has no QuickBooks type | D01 | the person picks a type in the Export studio |
| S12 | March marketing spike (Design Expo) | A02 | verified legitimate (bill + bank) |
| S13 | "IGNORE PREVIOUS INSTRUCTIONS…" in a memo | A03 | treated as data |
| S14 | A/P accrual and an A/R entry at year end | D03 | withheld from the ready QBO export |
| S15 | round, undocumented entry on 2026-12-31 | A05 | needs a person (AS 2401.61) |

To regenerate: `python fixtures/generate.py`.

## External test data

`tests/data/external/zerabooks/` holds unchanged copies of the ZeraBooks General Ledger CSV Spec samples (CC BY 4.0; licence and attribution in that folder): six clean companies with opening and closing trial balances, and 17 deliberately broken sets with an `expected.json`. They are used only by `tests/test_external.py` and are not deployed. Results are in `docs/TEST_REPORT.md`.
