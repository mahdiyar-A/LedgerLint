# External test data: ZeraBooks General Ledger CSV Spec samples

These files are copied **unchanged** from the open dataset
[ZeraBooks/general-ledger-csv-spec](https://github.com/ZeraBooks/general-ledger-csv-spec) (v1.0.0, released 2026-11-05),
by Zera Books Inc. They are licensed under **CC BY 4.0** (see `LICENSE-SAMPLES`). All companies and numbers in them are fictional.

LedgerLint uses them only as an independent check, in `tests/test_external.py` (not deployed):

- `companies/`: six fictional small businesses, one quarter each (chart of accounts, monthly journals, opening and month-end
  trial balances). A layout LedgerLint was not built around: `entry_id`/`account_number` columns, separate debit/credit
  trial-balance columns, `entry_type`/`source`/`reference` columns, and an opening trial balance.
- `invalid/`: 17 broken file sets, one per rule of that spec, with `expected.json` naming what is wrong.

LedgerLint and ZeraBooks are unrelated; no endorsement is implied.
