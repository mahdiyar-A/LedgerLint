"""Independent data: ZeraBooks General Ledger CSV Spec samples (CC BY 4.0, unchanged; see tests/data/external/zerabooks).

The layout is not LedgerLint's own: other column names, separate debit/credit trial balances, an opening trial balance.
Clean books must produce no false reconciliation findings, and each broken set must raise the matching LedgerLint rule.
"""
import json
import os

import pytest

from conftest import Session

Z = os.path.join(os.path.dirname(__file__), "data", "external", "zerabooks")
COMPANIES = sorted(os.listdir(os.path.join(Z, "companies")))
EXPECTED = json.load(open(os.path.join(Z, "invalid", "expected.json")))

# ZeraBooks rule -> LedgerLint rule(s) that must fire. GL-003 and GL-005 are deliberately not mapped: LedgerLint reads
# 'current asset' as an asset (it is one), and account-number ranges are a convention of that spec, not a principle.
EXPECT = {"GL-001": {"P09"}, "GL-002": {"I01"}, "GL-004": {"R06"}, "GL-006": {"J01"}, "GL-007": {"P07"}, "GL-008": {"J02"},
          "GL-009": {"R01"}, "GL-010": {"R05"}, "GL-011": {"S01"}, "GL-012": {"C02"}, "GL-013": {"P07"}, "GL-014": {"C01"},
          "GL-015": {"A04"}, "GL-016": {"A07", "R04"}, "GL-017": {"J06"}}


def _load(client, paths, start, end):
    s = Session(client)
    s._take(s.c.post("/api/session/new", json={}))
    st, j = s.upload(paths)
    assert st == 200, j
    st, j = s.post("/api/settings", settings={"period_start": start, "period_end": end, "currency": "USD"})
    assert st == 200, j
    for f in s.view["files"]:
        for sh in f["sheets"]:
            if not sh["recipe"]["confirmed"]:
                s.confirm(sh["name"])  # the person confirms the proposed roles; nothing else is changed
    st, j = s.post("/api/mapping/commit")
    assert st == 200, j
    return s


@pytest.mark.parametrize("company", COMPANIES)
def test_clean_quarter_rolls_forward_with_no_false_findings(client, company):
    d = os.path.join(Z, "companies", company)
    paths = [os.path.join(d, n) for n in ("chart-of-accounts.csv", "journal-2026-07.csv", "journal-2026-08.csv", "journal-2026-09.csv",
                                           "tb-2026-06-30.csv", "tb-2026-09-30.csv")]
    s = _load(client, paths, "2026-07-01", "2026-09-30")
    sheets = s.sheets()
    assert sheets["tb-2026-06-30.csv"]["recipe"]["tb_role"] == "opening" and sheets["tb-2026-09-30.csv"]["recipe"]["tb_role"] == "closing"
    gl = sheets["journal-2026-07.csv"]["recipe"]["field_map"]
    assert gl["account_name"] == "account_name" and "party" not in gl.values()  # an account-name column is not a counterparty
    assert s.view["conservation"]["unaccounted"] == 0
    rules = {f["rule_id"] for f in s.view["findings"]}
    assert rules <= {"D03"}, sorted((f["rule_id"], f["message"][:120]) for f in s.view["findings"] if f["rule_id"] != "D03")


def test_partial_ledger_without_opening_balances_is_one_clear_finding(client):
    d = os.path.join(Z, "companies", "juniper-lane-bakery")
    paths = [os.path.join(d, n) for n in ("chart-of-accounts.csv", "journal-2026-07.csv", "journal-2026-08.csv", "journal-2026-09.csv", "tb-2026-09-30.csv")]
    s = _load(client, paths, "2026-07-01", "2026-09-30")
    c04 = s.findings("C04")
    assert len(c04) == 1 and c04[0]["blocking"] and "opening" in c04[0]["message"]
    assert all(not f["blocking"] and f["severity"] == "info" for f in s.findings("C01"))  # symptoms, not 30 separate blockers
    assert not s.findings("A04")  # balances come from the trial balance, not from three months of movement


@pytest.mark.parametrize("case", EXPECTED, ids=[e["must_fail"] for e in EXPECTED])
def test_broken_set_raises_the_matching_rule(client, case):
    if case["must_fail"] not in EXPECT:
        pytest.skip("not a LedgerLint rule by design (see EXPECT)")
    d = os.path.join(os.path.dirname(Z), "zerabooks", case["folder"].replace("samples/", ""))
    s = _load(client, [os.path.join(d, v) for v in case["args"].values()], case["start"], case["end"])
    fired = {f["rule_id"] for f in s.view["findings"]}
    assert EXPECT[case["must_fail"]] & fired, (case["what_is_wrong"], sorted(fired))
