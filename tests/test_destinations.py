import copy
import csv
import io
import json
import os
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from engine.destinations import custom, generic, package, qbo_ca


def acc(aid, name, cat, parent=None, raw=None, status="active", subtype=None):
    return {"account_id": aid, "name": name, "category": cat, "category_raw": raw or cat, "subtype": subtype,
            "parent_id": parent, "active": True, "status": status, "status_reason": "",
            "src": [{"file_id": "coa.csv", "sheet_id": "COA", "row": 1}]}


def line(jid, lid, aid, dr=0, cr=0, date="2026-01-05", desc="", status="active"):
    return {"line_id": lid, "journal_id": jid, "date": date, "date_raw": date, "account_id": aid, "debit": dr,
            "credit": cr, "description": desc, "party": None, "currency": "CAD", "status": status,
            "status_reason": "", "src": [{"file_id": "gl.csv", "sheet_id": "GL", "row": 1}]}


@pytest.fixture
def snap():
    accounts = {
        "COA:r0": acc("1000", "Chequing", "Asset", subtype="Bank"),
        "COA:r1": acc("1200", "Accounts Receivable", "Asset"),
        "COA:r2": acc("2000", "Accounts Payable", "Liability"),
        "COA:r3": acc("6000", "Office", "Expense"),
        "COA:r4": acc("6010", "Supplies", "Expense", parent="6000"),
        "COA:r5": acc("4000", "Sales", "Revenue"),
    }
    lines = {
        "GL:r0": line("J1", "1", "6010", dr=12500, desc="paper"),
        "GL:r1": line("J1", "2", "1000", cr=12500),
        "GL:r2": line("J2", "1", "1200", dr=50000),   # AR journal -> withheld whole
        "GL:r3": line("J2", "2", "4000", cr=50000),
        "GL:r4": line("J3", "1", "6000", dr=1000),     # unbalanced, quarantined by caller
        "GL:r5": line("J3", "2", "1000", cr=900),
        "GL:r6": line("J4", "1", "6000", dr=777, status="excluded"),
    }
    return {"accounts": accounts, "lines": lines, "tb": {}, "bank": {}, "parties": {}, "bills": {}}


def rows_of(text):
    return list(csv.reader(io.StringIO(text)))


def files_by_path(res):
    return {f["path"]: f["content"] for f in res["files"]}


# ---------------------------------------------------------------- QBO

def test_qbo_headers_exact(snap):
    res = qbo_ca.build_qbo(snap, withheld_journals={"J3": "unbalanced"})
    f = files_by_path(res)
    assert rows_of(f[qbo_ca.COA_PATH])[0] == ["Account Name", "Type", "Detail Type", "Number"]
    assert rows_of(f[qbo_ca.JOURNAL_PATH])[0] == ["Journal No.", "Journal Date", "Account Name", "Description",
                                                  "Debits", "Credits", "Name"]
    assert f[qbo_ca.JOURNAL_PATH].endswith("\r\n")
    assert res["label"] == "documentation-validated; external import not tested"


def test_parent_child_naming_and_parent_first(snap):
    res = qbo_ca.build_qbo(snap, withheld_journals={"J3": "unbalanced"})
    coa = rows_of(files_by_path(res)[qbo_ca.COA_PATH])
    names = [r[0] for r in coa[1:]]
    assert "Office:Supplies" in names
    assert names.index("Office") < names.index("Office:Supplies")
    j = rows_of(files_by_path(res)[qbo_ca.JOURNAL_PATH])
    assert j[1] == ["J1", "05/01/2026", "Office:Supplies", "paper", "125.00", "", ""]
    assert j[2][2] == "Chequing" and j[2][5] == "125.00"


def test_full_name_cycle():
    accs = {"A": {"name": "A", "parent_id": "B"}, "B": {"name": "B", "parent_id": "A"}}
    name, err = qbo_ca.full_name("A", accs)
    assert name is None and "cycle" in err


def test_arap_journal_withheld_whole(snap):
    res = qbo_ca.build_qbo(snap, withheld_journals={"J3": "unbalanced"})
    assert res["scope"]["withheld_journals"]["J2"] == qbo_ca.ARAP_REASON
    jnos = [r[0] for r in rows_of(files_by_path(res)[qbo_ca.JOURNAL_PATH])[1:]]
    assert "J2" not in jnos  # neither the AR line nor its Sales offset
    assert "GL:r2" not in res["lineage"] and "GL:r3" not in res["lineage"]
    assert res["scope"]["withheld_debit"] == 50000 + 1000


def test_unbalanced_withheld_excluded_and_blocks_if_included(snap):
    res = qbo_ca.build_qbo(snap, withheld_journals={"J3": "unbalanced"})
    assert res["blockers"] == []
    assert res["scope"]["included_journal_ids"] == ["J1"]
    res2 = qbo_ca.build_qbo(snap)
    assert any("J3" in b and "unbalanced" in b for b in res2["blockers"])


def test_missing_type_blocker(snap):
    snap["accounts"]["COA:r9"] = acc("9999", "Clearing", None, raw="Clearing")
    res = qbo_ca.build_qbo(snap, withheld_journals={"J3": "x"})
    assert any("9999" in b and "type" in b for b in res["blockers"])
    row = next(r for r in res["account_rows"] if r["account_id"] == "9999")
    assert row["provenance"] == "missing" and row["type"] is None
    # a user override clears it
    res2 = qbo_ca.build_qbo(snap, overrides={"9999": {"type": "Other Current Assets", "detail": "Other current assets"}},
                            withheld_journals={"J3": "x"})
    assert res2["blockers"] == []
    assert next(r for r in res2["account_rows"] if r["account_id"] == "9999")["provenance"] == "user"


def test_duplicate_name_blocker(snap):
    snap["accounts"]["COA:r9"] = acc("1001", "chequing", "Asset")
    res = qbo_ca.build_qbo(snap, withheld_journals={"J3": "x"})
    assert any("duplicate QBO account name" in b for b in res["blockers"])


def test_type_proposals_and_provenance():
    p = qbo_ca.propose_account_type(acc("1", "Main Chequing", "Asset"))
    assert (p["type"], p["detail"], p["provenance"]) == ("Bank", "Chequing", "official_ca_sample")
    assert qbo_ca.propose_account_type(acc("2", "Trade payables", "Liability"))["type"] == qbo_ca.AP_TYPE
    assert qbo_ca.propose_account_type(acc("3", "GST/HST Payable", "Liability"))["type"] != qbo_ca.AP_TYPE
    assert qbo_ca.propose_account_type(acc("4", "Rent", "Expense"))["provenance"] == "profile_default"
    assert qbo_ca.propose_account_type(acc("5", "X", None))["provenance"] == "missing"
    official = {(o["type"], d) for o in qbo_ca.TYPE_OPTIONS if o["provenance"] == "official_ca_sample"
                for d in o["details"]}
    assert official == {("Bank", "Chequing"), ("Bank", "Money Market"), ("Bank", "Cash"),
                        ("Property Plant & Equipment", "Other fixed assets"),
                        ("Cost of Goods Sold", "Supplies and materials"), ("Cost of Sales", "Materials")}


def test_cogs_disagreement_warning(snap):
    snap["accounts"]["COA:r9"] = acc("5000", "Cost of goods sold", "Expense")
    res = qbo_ca.build_qbo(snap, withheld_journals={"J3": "x"})
    assert qbo_ca.COGS_DISAGREEMENT in res["warnings"]


def test_formula_like_import_cell_warns_not_mutated(snap):
    snap["lines"]["GL:r0"]["description"] = "=HYPERLINK(1)"
    res = qbo_ca.build_qbo(snap, withheld_journals={"J3": "x"})
    assert "=HYPERLINK(1)" in files_by_path(res)[qbo_ca.JOURNAL_PATH]
    assert any("=HYPERLINK" in w for w in res["warnings"])


def test_date_formats(snap):
    res = qbo_ca.build_qbo(snap, date_format="YYYY-MM-DD", withheld_journals={"J3": "x"})
    assert rows_of(files_by_path(res)[qbo_ca.JOURNAL_PATH])[1][1] == "2026-01-05"
    snap["lines"]["GL:r1"]["date"] = None
    assert any("date" in b for b in qbo_ca.build_qbo(snap, withheld_journals={"J3": "x"})["blockers"])


def test_reparse_passes_and_fails_on_tamper(snap):
    res = qbo_ca.build_qbo(snap, withheld_journals={"J3": "x"})
    expected = qbo_ca.expected_from_snapshot(snap, res["scope"]["included_journal_ids"])
    ok = qbo_ca.reparse_and_compare(res["files"], expected)
    assert ok["status"] == "passed" and ok["debit_total"] == 12500 and ok["credit_total"] == 12500
    tampered = copy.deepcopy(res["files"])
    for f in tampered:
        if f["path"] == qbo_ca.JOURNAL_PATH:
            f["content"] = f["content"].replace("Office:Supplies,paper,125.00", "Office:Supplies,paper,125.01")
    bad = qbo_ca.reparse_and_compare(tampered, expected)
    assert bad["status"] == "failed" and bad["per_account_mismatches"] == 1


# ---------------------------------------------------------------- generic

def test_generic_outputs_and_excluded_report(snap):
    res = generic.build_generic(snap)
    f = files_by_path(res)
    assert set(f) == {"import/accounts.csv", "import/journal_lines.csv", "reports/excluded_records.csv"}
    jl = rows_of(f["import/journal_lines.csv"])
    assert jl[0] == generic.LINE_HEADER and len(jl) == 7  # 6 active lines
    assert "GL:r6" not in [r[0] for r in jl]
    ex = rows_of(f["reports/excluded_records.csv"])
    assert ex[1][:3] == ["GL:r6", "lines", "excluded"]
    assert res["lineage"]["GL:r0"] == [{"file": "import/journal_lines.csv", "row": 1}]


# ---------------------------------------------------------------- custom

def test_template_parse_and_header_order_preserved(snap):
    tpl = custom.parse_template("acme.csv", b"Txn Date,Entry,Account,Memo,Dr,Cr,Extra\r\n05/01/2026,,,,,,\r\n")
    assert [c["name"] for c in tpl["columns"]] == ["Txn Date", "Entry", "Account", "Memo", "Dr", "Cr", "Extra"]
    assert tpl["notes"][0].startswith("Blank header-only template")
    recipe = custom.propose_recipe(tpl["columns"], tpl["template_hash"], name="acme")
    ops = {c["name"]: (c["op"], c["args"].get("field")) for c in recipe["columns"]}
    assert ops["Txn Date"] == ("date", "date") and ops["Dr"] == ("amount", "debit")
    assert ops["Account"] == ("field", "account_full_name") and ops["Extra"] == ("blank", None)
    assert next(c for c in recipe["columns"] if c["name"] == "Extra")["confidence"] == 0
    out = custom.apply_recipe(snap, recipe, {"J2": "x", "J3": "y"}, template=tpl)
    assert out["errors"] == []
    text = out["files"][0]["content"]
    assert out["files"][0]["path"] == "import/custom_acme.csv"
    assert rows_of(text)[0] == ["Txn Date", "Entry", "Account", "Memo", "Dr", "Cr", "Extra"]
    assert out["preview"][0]["Account"] == "Office:Supplies" and out["preview"][0]["Dr"] == "125.00"
    assert out["label"] == "template-validated, importer compatibility unverified"


def test_xlsx_template():
    from openpyxl import Workbook
    wb = Workbook()
    wb.active.append(["Date", "Debit"])
    buf = io.BytesIO()
    wb.save(buf)
    tpl = custom.parse_template("t.xlsx", buf.getvalue())
    assert [c["name"] for c in tpl["columns"]] == ["Date", "Debit"]


def test_required_column_empty_error(snap):
    recipe = custom.propose_recipe(custom.parse_columns(["Date", "Memo"])["columns"])
    recipe["columns"][1]["required"] = True  # Memo empty on most lines
    out = custom.apply_recipe(snap, recipe)
    assert any("required value is empty" in e for e in out["errors"])


def test_disallowed_op_rejected(snap):
    recipe = {"version": 1, "target_record": "journal_line",
              "columns": [{"name": "X", "op": "python", "args": {"code": "__import__('os')"}}]}
    out = custom.apply_recipe(snap, recipe)
    assert out["files"] == [] and any("not allowed" in e for e in out["errors"])
    recipe["columns"][0] = {"name": "X", "op": "field", "args": {"field": "secret"}}
    assert any("unknown field" in e for e in custom.apply_recipe(snap, recipe)["errors"])


def test_unconfirmed_constant_rejected(snap):
    recipe = {"version": 1, "target_record": "journal_line",
              "columns": [{"name": "Currency", "op": "constant", "args": {"value": "CAD"}}]}
    out = custom.apply_recipe(snap, recipe)
    assert out["files"] == [] and any("confirmed" in e for e in out["errors"])
    recipe["columns"][0]["confirmed"] = True
    out = custom.apply_recipe(snap, recipe)
    assert out["errors"] == [] and out["preview"][0] == {"Currency": "CAD"}


def test_template_order_mismatch_rejected(snap):
    tpl = custom.parse_columns(["A", "B"])
    recipe = custom.propose_recipe(["B", "A"])
    assert any("same order" in e for e in custom.apply_recipe(snap, recipe, template=tpl)["errors"])


# ---------------------------------------------------------------- package

def test_zip_manifest_hashes_deterministic(snap):
    res = qbo_ca.build_qbo(snap, withheld_journals={"J3": "x"})
    files = res["files"] + [{"path": "reports/findings.csv",
                             "content": package.write_csv([["=1+1"]], ["msg"], report=True), "kind": "report"}]
    z1 = package.build_zip(files, {"target": "qbo"})
    assert z1 == package.build_zip(files, {"target": "qbo"})
    zf = zipfile.ZipFile(io.BytesIO(z1))
    assert zf.namelist()[0] == "manifest.json"
    m = json.loads(zf.read("manifest.json"))
    by = {e["path"]: e for e in m["files"]}
    from engine.util import sha256_hex
    assert by[qbo_ca.JOURNAL_PATH]["sha256"] == sha256_hex(zf.read(qbo_ca.JOURNAL_PATH))
    assert by[qbo_ca.JOURNAL_PATH]["rows"] == 2 and by["reports/findings.csv"]["kind"] == "report"
    assert all(i.date_time == (1980, 1, 1, 0, 0, 0) for i in zf.infolist())
    with pytest.raises(ValueError):
        package.build_zip([{"path": "../evil.csv", "content": ""}], {})


def test_report_cell_sanitization():
    for s in ["=SUM(A1)", "+1", "-2", "@cmd"]:
        assert package.sanitize_report_cell(s) == "'" + s
    assert package.sanitize_report_cell("ok") == "ok" and package.sanitize_report_cell(5) == 5
    assert "'=SUM(A1)" in package.write_csv([["=SUM(A1)"]], ["h"], report=True)
    assert "'=SUM" not in package.write_csv([["=SUM(A1)"]], ["h"], report=False)
