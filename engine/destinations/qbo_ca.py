"""QuickBooks Online Canada destination profile (chart of accounts + journal entries).

Label: "documentation-validated; external import not tested". Nothing here has
been imported into a real QBO company; the profile follows Intuit's public
Canadian help pages (SOURCES, checked 2026-11-29).

Only these type/detail pairs come from official Canadian material
(provenance "official_ca_sample"):
  help page:              Bank/Chequing, Bank/Money Market,
                          Property Plant & Equipment/Other fixed assets,
                          Cost of Goods Sold/Supplies and materials
  CA sample .xls (Coa_sample_qbo_ca_en_02272026.xls):
                          Bank/Chequing, Bank/Cash,
                          Property Plant & Equipment/Other fixed assets,
                          Cost of Sales/Materials
The two official sources disagree on the COGS type label; that is surfaced as a
warning whenever a COGS pair is used.
"""
from __future__ import annotations

import csv
import io
import re

from engine.util import AmountError, fmt_cents, parse_amount_cents, parse_date
from engine.destinations.package import (active_records, add_lineage, formula_like_cells, natural_key,
                                         write_csv)

LABEL = "documentation-validated; external import not tested"

SOURCES = {
    "checked": "2026-11-29",
    "chart_of_accounts": "https://quickbooks.intuit.com/learn-support/en-ca/help-article/import-export-files/import-chart-accounts-quickbooks-online/L9Res1eb1_CA_en_CA",
    "journal_entries": "https://quickbooks.intuit.com/learn-support/en-ca/help-article/import-export-files/import-journal-entries-quickbooks-online/L4tQBwbs7_CA_en_CA",
    "import_order": "https://quickbooks.intuit.com/learn-support/en-ca/help-article/import-export-files/common-questions-importing-data-quickbooks-online/L4OYJRFdj_CA_en_CA",
    "coa_sample_file": "Coa_sample_qbo_ca_en_02272026.xls (official CA sample linked from the chart-of-accounts page)",
}

COA_PATH = "import/01_chart_of_accounts.csv"
JOURNAL_PATH = "import/02_journal_entries.csv"
COA_HEADER = ["Account Name", "Type", "Detail Type", "Number"]
JOURNAL_HEADER = ["Journal No.", "Journal Date", "Account Name", "Description", "Debits", "Credits", "Name"]

DATE_FORMATS = {"DD/MM/YYYY": "%d/%m/%Y", "MM/DD/YYYY": "%m/%d/%Y", "YYYY-MM-DD": "%Y-%m-%d"}

AR_TYPE = "Accounts receivable (A/R)"
AP_TYPE = "Accounts payable (A/P)"
ARAP_TYPES = {AR_TYPE, AP_TYPE}
ARAP_REASON = "AR/AP journal lines need counterparty mapping not yet tested"

OFFICIAL = "official_ca_sample"
DEFAULT = "profile_default"

PROFILE_DEFAULT_NOTE = (
    "Type/detail pairs marked profile_default are LedgerLint defaults, not verified against an official "
    "Canadian enum list. QBO's import review step will flag any invalid pair; confirm or override them.")

COGS_DISAGREEMENT = (
    "Official CA sources disagree on the COGS type: the help page shows 'Cost of Goods Sold / Supplies and "
    "materials', the downloadable CA sample shows 'Cost of Sales / Materials'. Check which label your QBO "
    "company shows and override if needed.")

# (type, detail, provenance)
_PAIRS = [
    ("Bank", "Chequing", OFFICIAL),
    ("Bank", "Money Market", OFFICIAL),
    ("Bank", "Cash", OFFICIAL),
    ("Property Plant & Equipment", "Other fixed assets", OFFICIAL),
    ("Cost of Goods Sold", "Supplies and materials", OFFICIAL),
    ("Cost of Sales", "Materials", OFFICIAL),
    (AR_TYPE, "Accounts receivable (A/R)", DEFAULT),
    ("Other Current Assets", "Other current assets", DEFAULT),
    ("Other Current Assets", "Inventory", DEFAULT),
    ("Other Current Assets", "Prepaid expenses", DEFAULT),
    ("Property Plant & Equipment", "Accumulated depreciation", DEFAULT),
    (AP_TYPE, "Accounts payable (A/P)", DEFAULT),
    ("Credit Card", "Credit Card", DEFAULT),
    ("Other Current Liabilities", "Other current liabilities", DEFAULT),
    ("Other Current Liabilities", "GST/HST payable", DEFAULT),
    ("Other Current Liabilities", "Payroll liabilities", DEFAULT),
    ("Other Current Liabilities", "Accrued liabilities", DEFAULT),
    ("Non-current Liabilities", "Long-term debt", DEFAULT),
    ("Equity", "Owner's equity", DEFAULT),
    ("Equity", "Retained earnings", DEFAULT),
    ("Equity", "Share capital", DEFAULT),
    ("Income", "Sales of product income", DEFAULT),
    ("Income", "Service/fee income", DEFAULT),
    ("Other Income", "Interest earned", DEFAULT),
    ("Other Income", "Other miscellaneous income", DEFAULT),
    ("Expenses", "Advertising/promotional", DEFAULT),
    ("Expenses", "Bank charges", DEFAULT),
    ("Expenses", "Insurance", DEFAULT),
    ("Expenses", "Legal and professional fees", DEFAULT),
    ("Expenses", "Meals and entertainment", DEFAULT),
    ("Expenses", "Office/general administrative expenses", DEFAULT),
    ("Expenses", "Payroll expenses", DEFAULT),
    ("Expenses", "Rent or lease payments", DEFAULT),
    ("Expenses", "Repair and maintenance", DEFAULT),
    ("Expenses", "Travel", DEFAULT),
    ("Expenses", "Utilities", DEFAULT),
    ("Expenses", "Other miscellaneous service cost", DEFAULT),
    ("Other Expense", "Depreciation", DEFAULT),
    ("Other Expense", "Other miscellaneous expense", DEFAULT),
]


def _type_options() -> list[dict]:
    grouped: dict[tuple[str, str], list[str]] = {}
    for t, d, p in _PAIRS:
        grouped.setdefault((t, p), []).append(d)
    return [{"type": t, "details": ds, "provenance": p} for (t, p), ds in grouped.items()]


TYPE_OPTIONS = _type_options()
_PAIR_PROVENANCE = {(t, d): p for t, d, p in _PAIRS}
COGS_TYPES = {"Cost of Goods Sold", "Cost of Sales"}


def _pair(t, d):
    return {"type": t, "detail": d, "provenance": _PAIR_PROVENANCE.get((t, d), DEFAULT)}


def _has(text: str, *words) -> bool:
    return any(re.search(r"\b" + re.escape(w) + r"\b", text) for w in words)


def propose_account_type(account: dict, overrides: dict | None = None) -> dict:
    """Propose a QBO {type, detail, provenance} for one canonical account.

    User overrides ({account_id: {type, detail}}) win with provenance "user".
    Unmappable accounts (no category, clearing/suspense) get type None, provenance "missing".
    """
    ov = (overrides or {}).get(account.get("account_id"))
    if ov:
        t, d = (ov.get("type") or None), (ov.get("detail") or None)
        return {"type": t, "detail": d, "provenance": "user" if t and d else "missing"}

    missing = {"type": None, "detail": None, "provenance": "missing"}
    cat = account.get("category")
    raw = str(account.get("category_raw") or "").lower()
    text = " ".join(str(account.get(k) or "") for k in ("name", "subtype", "category_raw")).lower()
    if cat is None or _has(raw, "clearing", "suspense") or _has(text, "suspense", "clearing"):
        return missing

    if cat == "Asset":
        if _has(text, "money market"):
            return _pair("Bank", "Money Market")
        if _has(text, "bank", "chequing", "checking"):
            return _pair("Bank", "Chequing")
        if _has(text, "petty cash", "cash on hand", "cash"):
            return _pair("Bank", "Cash")
        if _has(text, "gst", "hst", "pst", "qst", "itc", "tax"):
            return _pair("Other Current Assets", "Other current assets")
        if _has(text, "receivable", "receivables", "a/r", "ar"):
            return _pair(AR_TYPE, "Accounts receivable (A/R)")
        if _has(text, "accumulated depreciation", "accumulated amortization"):
            return _pair("Property Plant & Equipment", "Accumulated depreciation")
        if _has(text, "equipment", "furniture", "vehicle", "vehicles", "computer", "computers", "fixed",
                "property", "building", "leasehold", "machinery"):
            return _pair("Property Plant & Equipment", "Other fixed assets")
        if _has(text, "inventory"):
            return _pair("Other Current Assets", "Inventory")
        if _has(text, "prepaid"):
            return _pair("Other Current Assets", "Prepaid expenses")
        return _pair("Other Current Assets", "Other current assets")

    if cat == "Liability":
        if _has(text, "credit card", "visa", "mastercard", "amex"):
            return _pair("Credit Card", "Credit Card")
        if _has(text, "gst", "hst", "pst", "qst", "sales tax"):
            return _pair("Other Current Liabilities", "GST/HST payable")
        if _has(text, "payroll", "wages", "salaries", "source deductions", "vacation"):
            return _pair("Other Current Liabilities", "Payroll liabilities")
        if _has(text, "accrued", "accrual", "accruals"):
            return _pair("Other Current Liabilities", "Accrued liabilities")
        if _has(text, "loan", "loans", "mortgage", "long-term", "long term", "note payable", "notes payable"):
            return _pair("Non-current Liabilities", "Long-term debt")
        if _has(text, "payable", "payables", "a/p", "ap"):
            return _pair(AP_TYPE, "Accounts payable (A/P)")
        return _pair("Other Current Liabilities", "Other current liabilities")

    if cat == "Equity":
        if _has(text, "retained"):
            return _pair("Equity", "Retained earnings")
        if _has(text, "share capital", "common shares", "shares", "capital stock"):
            return _pair("Equity", "Share capital")
        return _pair("Equity", "Owner's equity")

    if cat == "Revenue":
        if _has(text, "interest"):
            return _pair("Other Income", "Interest earned")
        if _has(text, "other income", "miscellaneous", "gain"):
            return _pair("Other Income", "Other miscellaneous income")
        if _has(text, "service", "services", "consulting", "fee", "fees"):
            return _pair("Income", "Service/fee income")
        return _pair("Income", "Sales of product income")

    if cat == "Expense":
        if _has(text, "cogs", "cost of goods sold", "cost of sales", "materials", "purchases"):
            return _pair("Cost of Goods Sold", "Supplies and materials")
        if _has(text, "depreciation", "amortization"):
            return _pair("Other Expense", "Depreciation")
        for words, detail in [
            (("rent", "lease"), "Rent or lease payments"),
            (("advertising", "marketing", "promotion"), "Advertising/promotional"),
            (("bank charges", "bank fees", "service charges"), "Bank charges"),
            (("insurance",), "Insurance"),
            (("legal", "accounting", "professional", "audit"), "Legal and professional fees"),
            (("meals", "entertainment"), "Meals and entertainment"),
            (("wages", "salaries", "payroll"), "Payroll expenses"),
            (("repairs", "repair", "maintenance"), "Repair and maintenance"),
            (("travel",), "Travel"),
            (("utilities", "hydro", "electricity", "telephone", "internet"), "Utilities"),
            (("office", "supplies", "software", "postage"), "Office/general administrative expenses"),
        ]:
            if _has(text, *words):
                return _pair("Expenses", detail)
        return _pair("Expenses", "Other miscellaneous service cost")

    return missing


def full_name(account_id, accounts_by_id: dict) -> tuple[str | None, str | None]:
    """'Grandparent:Parent:Child' path by account name. Returns (name, error)."""
    parts, seen, cur = [], set(), account_id
    while cur not in (None, ""):
        if cur in seen:
            return None, f"account {account_id}: parent cycle via {cur}"
        seen.add(cur)
        acc = accounts_by_id.get(cur)
        if acc is None:
            if cur == account_id:
                return None, f"account {account_id} not in chart of accounts"
            return None, f"account {account_id}: parent {cur} not in chart of accounts"
        name = str(acc.get("name") or "").strip()
        if not name:
            return None, f"account {cur} has no name"
        if ":" in name:
            return None, f"account {cur} name {name!r} contains ':' which QBO reads as a subaccount separator"
        parts.append(name)
        cur = acc.get("parent_id")
    return ":".join(reversed(parts)), None


def _accounts_by_id(snapshot) -> tuple[dict, dict, list[str]]:
    """account_id -> record and account_id -> rid over active accounts (first wins)."""
    by_id, rid_of, dupes = {}, {}, []
    for rid, a in active_records(snapshot, "accounts"):
        aid = a.get("account_id")
        if aid in by_id:
            dupes.append(f"duplicate active account_id {aid} ({rid_of[aid]}, {rid})")
            continue
        by_id[aid], rid_of[aid] = a, rid
    return by_id, rid_of, dupes


def _fmt_date(d, fmt):
    return d.strftime(DATE_FORMATS[fmt]) if d else ""


def _line_date(line):
    raw = line.get("date")
    return parse_date(raw, "YYYY-MM-DD") if raw else None


def _journal_groups(snapshot) -> dict[str, list[tuple[str, dict]]]:
    groups: dict[str, list] = {}
    for rid, ln in active_records(snapshot, "lines"):
        groups.setdefault(str(ln.get("journal_id") or ""), []).append((rid, ln))
    for lines in groups.values():
        lines.sort(key=lambda x: (natural_key(x[1].get("line_id")), natural_key(x[0])))
    return groups


def build_qbo(snapshot: dict, overrides: dict | None = None, date_format: str = "DD/MM/YYYY",
              withheld_journals: dict | None = None) -> dict:
    """Build the QBO Canada COA + journal CSVs with lineage, blockers, warnings and scope."""
    overrides = overrides or {}
    blockers: list[str] = []
    warnings: list[str] = [PROFILE_DEFAULT_NOTE,
                           f"Journal Date uses {date_format}; it must match the date format chosen in the QBO "
                           "import screen / company settings.",
                           "Import the chart of accounts before journals; turn off account numbers in QBO before "
                           "importing journal entries (per Intuit CA guidance).",
                           "Name column is left blank: it is only required for A/R and A/P lines, which are withheld."]
    if date_format not in DATE_FORMATS:
        blockers.append(f"unsupported date format {date_format!r}; choose one of {', '.join(DATE_FORMATS)}")
        date_format = "YYYY-MM-DD"

    by_id, rid_of, dupes = _accounts_by_id(snapshot)
    blockers += dupes

    # ---- chart of accounts
    account_rows, names_seen, used_cogs = [], {}, False
    for aid, acc in by_id.items():
        fname, err = full_name(aid, by_id)
        if err:
            blockers.append(err)
        prop = propose_account_type(acc, overrides)
        if prop["provenance"] == "missing":
            blockers.append(f"account {aid} ({acc.get('name')}): QBO type/detail type missing; map it before export")
        elif prop["provenance"] == "user" and (prop["type"], prop["detail"]) not in _PAIR_PROVENANCE:
            warnings.append(f"account {aid}: user pair {prop['type']} / {prop['detail']} is not in this profile's "
                            "option list; QBO import review will confirm it")
        used_cogs |= prop["type"] in COGS_TYPES
        if fname:
            key = fname.lower()
            if key in names_seen:
                blockers.append(f"duplicate QBO account name {fname!r} (accounts {names_seen[key]} and {aid}); "
                                "QBO needs unique names")
            names_seen.setdefault(key, aid)
        account_rows.append({"rid": rid_of[aid], "account_id": aid, "name": acc.get("name"), "full_name": fname,
                             "type": prop["type"], "detail": prop["detail"], "provenance": prop["provenance"],
                             "depth": (fname or "").count(":")})
    if used_cogs:
        warnings.append(COGS_DISAGREEMENT)
    account_rows.sort(key=lambda r: (r["depth"], natural_key(r["account_id"])))  # parents before children
    type_of = {r["account_id"]: r["type"] for r in account_rows}
    name_of = {r["account_id"]: r["full_name"] for r in account_rows}

    lineage: dict = {}
    coa_cells = []
    for i, r in enumerate(account_rows, start=1):
        coa_cells.append([r["full_name"] or "", r["type"] or "", r["detail"] or "", r["account_id"] or ""])
        add_lineage(lineage, r["rid"], COA_PATH, i)

    # ---- journals
    groups = _journal_groups(snapshot)
    withheld = {}
    for jid, reason in (withheld_journals or {}).items():
        if str(jid) in groups:
            withheld[str(jid)] = reason
    for jid, lines in groups.items():
        if jid not in withheld and any(type_of.get(ln.get("account_id")) in ARAP_TYPES for _, ln in lines):
            withheld[jid] = ARAP_REASON

    journal_rows, j_cells, included = [], [], []
    withheld_dr = withheld_cr = 0
    currencies = set()
    for jid in sorted(groups, key=natural_key):
        lines = groups[jid]
        if jid in withheld:
            withheld_dr += sum(int(ln.get("debit") or 0) for _, ln in lines)
            withheld_cr += sum(int(ln.get("credit") or 0) for _, ln in lines)
            continue
        included.append(jid)
        if not jid:
            blockers.append(f"{len(lines)} line(s) have no journal number")
        dates = {_line_date(ln) for _, ln in lines}
        if None in dates:
            blockers.append(f"journal {jid}: invalid or missing date")
        elif len(dates) > 1:
            blockers.append(f"journal {jid}: lines carry {len(dates)} different dates; a QBO journal has one date")
        jdate = min((d for d in dates if d), default=None)
        dr = sum(int(ln.get("debit") or 0) for _, ln in lines)
        cr = sum(int(ln.get("credit") or 0) for _, ln in lines)
        if dr != cr:
            blockers.append(f"journal {jid}: unbalanced (debits {fmt_cents(dr)} vs credits {fmt_cents(cr)})")
        for rid, ln in lines:
            aid = ln.get("account_id")
            d, c = int(ln.get("debit") or 0), int(ln.get("credit") or 0)
            if aid not in by_id:
                blockers.append(f"line {rid}: account {aid} is not in the exported chart of accounts")
            if d < 0 or c < 0:
                blockers.append(f"line {rid}: negative amount")
            if d and c:
                blockers.append(f"line {rid}: has both a debit and a credit")
            if not d and not c:
                warnings.append(f"line {rid}: zero-amount line (QBO may reject it)")
            cur = (ln.get("currency") or "").strip().upper()
            if cur and cur != "CAD":
                currencies.add(cur)
            row = {"Journal No.": jid, "Journal Date": _fmt_date(jdate, date_format),
                   "Account Name": name_of.get(aid) or "", "Description": ln.get("description") or "",
                   "Debits": fmt_cents(d) if d else "", "Credits": fmt_cents(c) if c else "", "Name": ""}
            j_cells.append(row)
            journal_rows.append({"rid": rid, **row})
            add_lineage(lineage, rid, JOURNAL_PATH, len(j_cells))
    if currencies:
        warnings.append(f"non-CAD currency on lines ({', '.join(sorted(currencies))}); this profile exports "
                        "home-currency amounts only")
    if not included:
        warnings.append("no journals are eligible for the ready journal file")

    for path, header, rows in ((COA_PATH, COA_HEADER, coa_cells), (JOURNAL_PATH, JOURNAL_HEADER, j_cells)):
        cells = formula_like_cells(path, header, rows)
        if cells:
            warnings.append("import cells start with = + - @ (left unchanged; check before importing): "
                            + "; ".join(cells[:20]) + (f" (+{len(cells) - 20} more)" if len(cells) > 20 else ""))

    files = [{"path": COA_PATH, "content": write_csv(coa_cells, COA_HEADER), "kind": "import"},
             {"path": JOURNAL_PATH, "content": write_csv(j_cells, JOURNAL_HEADER), "kind": "import"}]
    return {
        "label": LABEL, "sources": SOURCES, "date_format": date_format, "type_options": TYPE_OPTIONS,
        "files": files, "lineage": lineage, "blockers": blockers, "warnings": warnings,
        "scope": {"included_journals": len(included), "included_journal_ids": included,
                  "withheld_journals": withheld, "withheld_debit": withheld_dr, "withheld_credit": withheld_cr},
        "account_rows": account_rows, "journal_rows": journal_rows,
    }


def expected_from_snapshot(snapshot: dict, included_journal_ids) -> list[dict]:
    """Expected journal lines straight from the snapshot (independent of the CSV writer)."""
    by_id, _, _ = _accounts_by_id(snapshot)
    keep = set(map(str, included_journal_ids))
    out = []
    for _, ln in active_records(snapshot, "lines"):
        jid = str(ln.get("journal_id") or "")
        if jid in keep:
            out.append({"journal_id": jid, "account_full_name": full_name(ln.get("account_id"), by_id)[0] or "",
                        "debit": int(ln.get("debit") or 0), "credit": int(ln.get("credit") or 0)})
    return out


def reparse_and_compare(files: list[dict], expected_lines: list[dict]) -> dict:
    """Re-read the generated journal CSV and compare per-account debits/credits and counts."""
    def fail(detail):
        return {"status": "failed", "detail": detail, "per_account_mismatches": 0, "checked_accounts": 0,
                "debit_total": 0, "credit_total": 0}

    f = next((f for f in files if f["path"] == JOURNAL_PATH), None)
    if f is None:
        return fail("journal file not found in output")
    text = f["content"] if isinstance(f["content"], str) else f["content"].decode("utf-8")
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames != JOURNAL_HEADER:
        return fail(f"journal header mismatch: {reader.fieldnames}")

    actual: dict[str, list[int]] = {}
    journals, n_rows = set(), 0
    try:
        for row in reader:
            n_rows += 1
            acc = actual.setdefault(row["Account Name"], [0, 0])
            acc[0] += parse_amount_cents(row["Debits"]) or 0
            acc[1] += parse_amount_cents(row["Credits"]) or 0
            journals.add(row["Journal No."])
    except AmountError as e:
        return fail(f"unparseable amount in row {n_rows}: {e}")

    expected: dict[str, list[int]] = {}
    for ln in expected_lines:
        acc = expected.setdefault(ln["account_full_name"], [0, 0])
        acc[0] += int(ln["debit"])
        acc[1] += int(ln["credit"])
    exp_journals = {str(ln["journal_id"]) for ln in expected_lines}

    mismatches = []
    for name in sorted(set(actual) | set(expected)):
        a, e = actual.get(name, [0, 0]), expected.get(name, [0, 0])
        if a != e:
            mismatches.append(f"{name}: debits {fmt_cents(a[0])} vs expected {fmt_cents(e[0])}, "
                              f"credits {fmt_cents(a[1])} vs expected {fmt_cents(e[1])}")
    problems = list(mismatches)
    if len(journals) != len(exp_journals):
        problems.append(f"journal count {len(journals)} vs expected {len(exp_journals)}")
    if n_rows != len(expected_lines):
        problems.append(f"line count {n_rows} vs expected {len(expected_lines)}")
    dt = sum(a[0] for a in actual.values())
    ct = sum(a[1] for a in actual.values())
    ok = not problems
    detail = (f"reparsed {n_rows} lines in {len(journals)} journals; debits and credits match per account"
              if ok else "; ".join(problems[:10]))
    return {"status": "passed" if ok else "failed", "detail": detail, "per_account_mismatches": len(mismatches),
            "checked_accounts": len(set(actual) | set(expected)), "debit_total": dt, "credit_total": ct}
