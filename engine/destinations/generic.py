"""Generic canonical CSV destination: always available, clearly scoped data + exceptions report."""
from __future__ import annotations

from engine.util import fmt_cents
from engine.destinations.package import (active_records, add_lineage, formula_like_cells, natural_key,
                                         src_cells, write_csv)

LABEL = "canonical generic CSV (LedgerLint data contract v1); not a specific importer format"

ACCOUNT_HEADER = ["rid", "account_id", "name", "category", "category_raw", "subtype", "parent_id", "active",
                  "source_file", "source_row"]
LINE_HEADER = ["rid", "journal_id", "line_id", "date", "account_id", "debit", "credit", "description", "party",
               "currency", "source_file", "source_row"]
TB_HEADER = ["rid", "account_id", "account_name", "opening", "closing", "source_file", "source_row"]
BANK_HEADER = ["rid", "bank_txn_id", "date", "amount", "description", "reference", "source_file", "source_row"]
EXCLUDED_HEADER = ["rid", "record_type", "status", "status_reason", "key", "source_file", "source_row"]

_KEY_FIELD = {"accounts": "account_id", "lines": "line_id", "tb": "account_id", "bank": "bank_txn_id",
              "parties": "party_id", "bills": "doc_id"}


def _money(v):
    return fmt_cents(v) if v is not None else ""


def _accounts(rid, a):
    return [rid, a.get("account_id"), a.get("name"), a.get("category"), a.get("category_raw"), a.get("subtype"),
            a.get("parent_id"), "" if a.get("active") is None else str(bool(a.get("active"))).lower(), *src_cells(a)]


def _lines(rid, ln):
    return [rid, ln.get("journal_id"), ln.get("line_id"), ln.get("date"), ln.get("account_id"),
            _money(ln.get("debit") or 0), _money(ln.get("credit") or 0), ln.get("description"), ln.get("party"),
            ln.get("currency"), *src_cells(ln)]


def _tb(rid, t):
    return [rid, t.get("account_id"), t.get("account_name"), _money(t.get("opening")), _money(t.get("closing")),
            *src_cells(t)]


def _bank(rid, b):
    return [rid, b.get("bank_txn_id"), b.get("date"), _money(b.get("amount")), b.get("description"),
            b.get("reference"), *src_cells(b)]


_SPECS = [  # (snapshot key, path, header, row builder, always emit)
    ("accounts", "import/accounts.csv", ACCOUNT_HEADER, _accounts, True),
    ("lines", "import/journal_lines.csv", LINE_HEADER, _lines, True),
    ("tb", "import/trial_balance.csv", TB_HEADER, _tb, False),
    ("bank", "import/bank.csv", BANK_HEADER, _bank, False),
]


def _line_order(item):
    rid, ln = item
    return (natural_key(ln.get("journal_id")), natural_key(ln.get("line_id")), natural_key(rid))


def build_generic(snapshot: dict) -> dict:
    """Active records as canonical CSVs, plus reports/excluded_records.csv for everything else."""
    files, lineage, warnings, counts = [], {}, [], {}
    for key, path, header, build, always in _SPECS:
        recs = active_records(snapshot, key)
        if key == "lines":
            recs.sort(key=_line_order)
        if not recs and not always:
            continue
        rows = []
        for i, (rid, rec) in enumerate(recs, start=1):
            rows.append(build(rid, rec))
            add_lineage(lineage, rid, path, i)
        cells = formula_like_cells(path, header, rows)
        if cells:
            warnings.append("import cells start with = + - @ (left unchanged): " + "; ".join(cells[:20]))
        files.append({"path": path, "content": write_csv(rows, header), "kind": "import"})
        counts[key] = len(rows)

    excluded = []
    for key, recs in (snapshot or {}).items():
        if not isinstance(recs, dict):
            continue
        for rid in sorted(recs, key=natural_key):
            r = recs[rid]
            if r.get("status") != "active":
                excluded.append([rid, key, r.get("status"), r.get("status_reason"),
                                 r.get(_KEY_FIELD.get(key, ""), ""), *src_cells(r)])
    if excluded:
        path = "reports/excluded_records.csv"
        files.append({"path": path, "content": write_csv(excluded, EXCLUDED_HEADER, report=True), "kind": "report"})
        for i, row in enumerate(excluded, start=1):
            add_lineage(lineage, row[0], path, i)
    counts["excluded"] = len(excluded)
    return {"label": LABEL, "files": files, "lineage": lineage, "blockers": [], "warnings": warnings,
            "counts": counts}
