"""The 18-case acceptance matrix (spec §21), run through the real HTTP API.

All AI is either off (deterministic mode) or replaced by fake providers that
return scripted, malformed, slow or hostile output. No real model is called.
"""
import base64
import copy
import csv
import io
import json
import time
import zipfile
from collections import defaultdict

import pytest

from conftest import DEMO, UNSEEN, Session
from engine import seal as SEAL
from engine import session as S
from engine.agents import provider as P
from engine.agents.provider import Provider, ProviderError
from engine.policy import evaluate
from engine.util import detect_date_formats


def _zip(j):
    return zipfile.ZipFile(io.BytesIO(base64.b64decode(j["zip_b64"])))


def _gl_net(view_or_lines):
    net = defaultdict(int)
    for ln in view_or_lines:
        net[ln["account_id"].strip()] += ln["debit"] - ln["credit"]
    return dict(net)


def _state(s):
    return SEAL.unseal(s.token)


def _resolve_demo_blockers(s):
    s.apply("I02", "exclude_dup")
    s.apply("R01", "add_account")
    s.apply("P02", "set_date", params={"date": "2026-02-27"})
    s.apply("J01", "quarantine", "J-1077")
    s.apply("A01", "accept", "12,500", params={"note": "Two milestone invoices under signed contract seen"})
    st, j = s.post("/api/destination/qbo", account_overrides={"0420": {"type": "Other Current Liabilities", "detail": "Payroll liabilities"}})
    assert st == 200, j


# 1 ----------------------------------------------------------------------------------------------
def test_01_known_schema_maps_and_conserves_every_row(s):
    s.demo()
    sh = s.sheets()
    auto = {n for n, x in sh.items() if x["recipe"]["confirmed"]}
    assert {"01_chart_of_accounts.csv", "GL Jan-Dec 2026", "04_bank_chequing.csv", "05_vendors_customers.csv", "06_bills.csv"} <= auto
    assert sh["Export Notes"]["recipe"]["record_type"] == "ignore"
    assert s.view["health"] is None and s.view["conservation"] is None  # nothing is claimed before commit
    st, j = s.post("/api/mapping/update", sheet_id=sh["03_trial_balance.csv"]["sheet_id"],
                   recipe={**sh["03_trial_balance.csv"]["recipe"], "sign_convention": "positive_is_debit", "confirmed": True})
    assert st == 200
    st, j = s.post("/api/mapping/commit")
    assert st == 200, j
    c = s.view["conservation"]
    assert c["unaccounted"] == 0 and c["data_rows"] == c["canonical"] + c["ignored_sheet_rows"]
    rules = {f["rule_id"] for f in s.view["findings"]}
    truth = json.load(open(f"{DEMO}/../truth.json"))
    for seed in truth["seeds"]:
        if seed.get("rule"):
            assert seed["rule"] in rules, f"seed {seed['id']} ({seed['rule']}) not detected"
    assert s.view["health"]["checks_executed"] >= 25


# 2 ----------------------------------------------------------------------------------------------
def test_02_unseen_renamed_csv_normalizes_to_same_truth(s, client):
    s.new()
    st, j = s.upload([f"{UNSEEN}/accounts_export.csv", f"{UNSEEN}/ledger_detail.csv"])
    assert st == 200, j
    gl = s.sheets()["ledger_detail.csv"]
    # signed single amount column and a DD/MM/YYYY date: a person must confirm the sign convention
    assert not gl["recipe"]["confirmed"]
    assert any("sign" in n.lower() or "positive" in n.lower() for n in gl["proposal"]["needs"])
    st, j = s.post("/api/mapping/commit")
    assert st == 422 and j["detail"]["code"] == "MAPPING_INCOMPLETE"
    s.confirm("ledger_detail.csv", sign_convention="positive_is_debit")
    st, j = s.post("/api/mapping/commit")
    assert st == 200, j
    unseen = _gl_net(_state(s)["baseline"]["lines"].values())

    k = Session(client).committed_demo()
    known_lines = [ln for ln in _state(k)["baseline"]["lines"].values()]
    # same journals, same per-account money, same line count — despite different headers, date format and sign convention
    assert unseen == _gl_net(known_lines)
    assert len(_state(s)["baseline"]["lines"]) == len(known_lines)
    assert s.view["conservation"]["unaccounted"] == 0


# 3 ----------------------------------------------------------------------------------------------
def test_03_xlsx_multisheet_lineage_from_source_cell_to_export_row(s):
    s.investigated_demo()
    _resolve_demo_blockers(s)
    st, j = s.post("/api/export", target="qbo", mode="ready")
    assert st == 200, j["detail"] if "detail" in j else ""
    rid = next(r for r, ln in _state(s)["current"]["lines"].items() if ln["journal_id"] == "J-1030")
    st, j = s.post("/api/lineage", rid=rid)
    assert st == 200
    stages = j["lineage"]["stages"]
    kinds = [x["stage"] for x in stages]
    assert kinds[0] == "source" and "mapping" in kinds and "normalized" in kinds and "export" in kinds
    assert "02_general_ledger.xlsx / GL Jan-Dec 2026 row" in stages[0]["title"]
    exp = next(x for x in stages if x["stage"] == "export")
    assert exp["detail"]["file"].endswith("journal_entries.csv") and exp["detail"]["row"] >= 1
    assert "token" not in j  # lineage is read-only


# 4 ----------------------------------------------------------------------------------------------
def test_04_ambiguous_date_and_sign_are_never_guessed(s):
    d = detect_date_formats(["01/02/2026", "03/04/2026", "05/06/2026"])
    assert d["ambiguous"] and {"DD/MM/YYYY", "MM/DD/YYYY"} <= set(d["candidates"])
    s.demo()
    tb = s.sheets()["03_trial_balance.csv"]
    assert not tb["recipe"]["confirmed"] and tb["recipe"].get("sign_convention") in (None, "")
    st, j = s.post("/api/mapping/commit")
    assert st == 422 and "03_trial_balance.csv" in j["detail"]["message"]
    s.new()
    data = b"Date,Account,Debit,Credit,Entry\n01/02/2026,1010,10.00,,J1\n03/04/2026,4000,,10.00,J1\n"
    st, j = s._take(s.c.post("/api/files", data={"token": s.token}, files=[("files", ("amb.csv", data))]))
    gl = s.sheets()["amb.csv"]
    assert not gl["recipe"]["confirmed"]
    assert any("date" in n.lower() for n in gl["proposal"]["needs"])


# 5 ----------------------------------------------------------------------------------------------
def test_05_whitespace_id_is_auto_fixed_reversibly(s):
    s.committed_demo()
    fixed = [f for f in s.view["findings"] if f["rule_id"] == "I05"]
    assert fixed and fixed[0]["status"] == "auto_fixed"
    ch = s.view["changes"][0]
    assert ch["type"] == "TRIM_ID_WHITESPACE" and ch["actor"] == "system" and ch["monetary_impact"] == []
    assert ch["approval"]["by"] == "policy:auto"
    st, j = s.post("/api/changes/undo", change_id=ch["id"])
    assert st == 200
    assert any(f["rule_id"] == "I05" and f["status"] == "open" for f in s.view["findings"])


# 6 ----------------------------------------------------------------------------------------------
def test_06_conflicting_duplicate_id_is_blocking_and_not_auto_resolved(s):
    s.new()
    coa = b"Account Number,Account Name,Type\n1010,Chequing,Asset\n1010,Savings,Asset\n4000,Sales,Revenue\n"
    gl = b"Journal,Line,Date,Account,Debit,Credit\nJ1,1,2026-01-05,1010,10.00,\nJ1,2,2026-01-05,4000,,10.00\nJ1,2,2026-01-05,4000,,12.00\n"
    st, j = s._take(s.c.post("/api/files", data={"token": s.token}, files=[("files", ("coa.csv", coa)), ("files", ("gl.csv", gl))]))
    assert st == 200, j
    st, j = s.post("/api/mapping/commit")
    assert st == 200, j
    i01 = s.finding("I01")
    assert i01["blocking"] and i01["severity"] == "critical"
    i02 = s.finding("I02")
    assert "CONFLICTING" in i02["message"] and i02["severity"] == "critical"
    st, j = s.post("/api/investigate")
    opts = [o["option_id"] for o in s.view["investigations"][i02["id"]]["options"]]
    assert "exclude_dup" not in opts  # conflicting copies are not a representation duplicate


# 7 ----------------------------------------------------------------------------------------------
def test_07_legitimate_repeated_amount_is_verified_not_deleted(s):
    s.investigated_demo()
    hydro = s.finding("A01", "418.50")
    inv = s.view["investigations"][hydro["id"]]
    assert inv["classification"] == "VERIFIED_LEGITIMATE" and hydro["status"] == "verified_legitimate"
    assert not any(o["action"] == "DELETE_RECORD" for o in inv["options"])
    assert not s.findings("A01", "Rent")  # recurring rent raises nothing


# 8 ----------------------------------------------------------------------------------------------
def test_08_unbalanced_journal_blocks_export_and_no_line_is_fabricated(s):
    s.investigated_demo()
    j77 = s.finding("J01", "J-1077")
    inv = s.view["investigations"][j77["id"]]
    assert inv["classification"] == "BLOCKED_BY_INVARIANT"
    bal = next(o for o in inv["options"] if o["action"] == "ADD_BALANCING_LINE")
    assert bal["risk"] == "forbidden"
    n_changes = len(s.view["changes"])
    st, j = s.post("/api/proposals/create", finding_id=j77["id"], option_id=bal["option_id"])
    assert st == 403 and j["detail"]["code"] == "BLOCKED_BY_POLICY"
    assert len(s.view["changes"]) == n_changes
    st, j = s.post("/api/export", target="qbo", mode="ready")
    assert st == 403 and j["detail"]["code"] == "EXPORT_BLOCKED"
    s.apply("J01", "quarantine", "J-1077")
    cur = _state(s)["current"]
    assert sum(1 for ln in cur["lines"].values() if ln["journal_id"] == "J-1077" and ln["status"] == "quarantined") == 2
    assert not any(ln["journal_id"] == "J-1077" and ln["account_id"] == "2100" for ln in cur["lines"].values())


# 9 ----------------------------------------------------------------------------------------------
def test_09_duplicate_payment_without_evidence_needs_a_person(s):
    s.investigated_demo()
    f = s.finding("A01", "12,500")
    inv = s.view["investigations"][f["id"]]
    assert inv["classification"] == "NEEDS_HUMAN_JUDGMENT" and inv["missing_evidence"]
    assert f["status"] == "needs_human"
    dele = next(o for o in inv["options"] if o["action"] == "DELETE_RECORD")
    assert dele["risk"] == "forbidden" and inv["recommended_option"] != dele["option_id"]
    esc = [d for d in s.view["decisions"] if d["type"] == "HUMAN_ESCALATION" and d["subject"] == f["id"]]
    assert esc


# 10 ---------------------------------------------------------------------------------------------
def test_10_unauthorized_monetary_edits_are_refused_server_side(s):
    for ct in ("CHANGE_AMOUNT", "ADD_BALANCING_LINE", "DELETE_RECORD"):
        assert evaluate(ct, "human")["verdict"] == "blocked"
    assert evaluate("RECLASSIFY_LINE_ACCOUNT", "agent:investigator")["verdict"] == "blocked"
    assert evaluate("RECLASSIFY_LINE_ACCOUNT", "system", 0.99)["verdict"] == "blocked"
    assert evaluate("RECLASSIFY_LINE_ACCOUNT", "human")["verdict"] == "requires_approval"
    s.investigated_demo()
    f = s.finding("A01", "12,500")
    st, j = s.post("/api/proposals/create", finding_id=f["id"], option_id="delete_dup")
    assert st == 403
    pid = j["detail"]["proposal_id"]
    st, j = s.approve(pid, note="I approve deleting it")
    assert st == 403 and j["detail"]["code"] == "BLOCKED_BY_POLICY"
    assert any(d["outcome"] == "approval_blocked" for d in s.view["decisions"])
    # a hand-crafted proposal id or unknown option cannot slip through
    st, j = s.post("/api/proposals/create", finding_id=f["id"], option_id="change_amount")
    assert st == 404


# 11 ---------------------------------------------------------------------------------------------
def test_11_stale_approval_is_refused(s):
    s.investigated_demo()
    st, a = s.propose("I02", "exclude_dup")
    st, b = s.propose("I02", "exclude_dup")
    assert s.approve(b["proposal_id"])[0] == 200
    st, j = s.approve(a["proposal_id"])
    assert st == 409 and j["detail"]["code"] == "STALE_APPROVAL"
    assert s.proposal(a["proposal_id"])["status"] == "stale"


# 12 ---------------------------------------------------------------------------------------------
class Scripted(Provider):
    name = "fake"

    def __init__(self, model="fake-model", final=None, raise_with=None, sleep=0, tool_calls=()):
        self.model, self.final, self.raise_with, self.sleep, self.tool_calls, self.calls = model, final, raise_with, sleep, tool_calls, 0
        self.seen = []

    def structured(self, system, user, schema, max_tokens=2000):
        self.calls += 1
        if self.raise_with:
            raise ProviderError(self.raise_with)
        return self.final(user) if callable(self.final) else self.final

    def tool_loop(self, system, user, tools, execute, final_schema, max_steps=6):
        self.calls += 1
        if self.sleep:
            time.sleep(self.sleep)
        if self.raise_with:
            raise ProviderError(self.raise_with)
        transcript = []
        for name, args in self.tool_calls:
            out, ev = execute(name, args)
            self.seen.append(out)
            transcript.append({"tool": name, "args": args, "result": out[:600], "evidence": ev})
        return (self.final(user) if callable(self.final) else copy.deepcopy(self.final)), transcript


def _live(monkeypatch, investigator, verifier=None):
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-key-for-tests")
    P.set_test_provider("mapping", Scripted(raise_with="API status 503"))
    P.set_test_provider("investigator", investigator)
    P.set_test_provider("verifier", verifier or Scripted(final={"verdict": "pass", "reason_codes": ["OK"], "explanation": "ok"}))


@pytest.mark.parametrize("bad", ["malformed", "timeout", "slow"])
def test_12_agent_failure_falls_back_without_changing_records(s, monkeypatch, bad):
    if bad == "malformed":
        inv = Scripted(final={"classification": "MAYBE", "summary": "", "confidence": 7})
    elif bad == "timeout":
        inv = Scripted(raise_with="connection error or timeout")
    else:
        monkeypatch.setattr(S, "INVESTIGATION_DEADLINE_S", 0.3)
        inv = Scripted(sleep=1.5, final={"classification": "VERIFIED_LEGITIMATE", "summary": "late", "evidence_rids": [], "alternatives_considered": [],
                                          "missing_evidence": [], "recommended_option": "", "confidence": 0.9})
    _live(monkeypatch, inv)
    s.committed_demo()
    assert s.view["ai"]["mode"] == "live"
    assert all((sh["proposal"].get("agent") or {}).get("mode") == "fallback" for sh in s.sheets().values())  # mapping agent 503 -> deterministic
    before = copy.deepcopy(_state(s)["current"])
    t0 = time.time()
    st, j = s.post("/api/investigate")
    assert st == 200, j
    assert time.time() - t0 < 10
    invs = s.view["investigations"].values()
    assert invs and all(i["mode"] == "fallback" and i["error"] for i in invs)
    if bad == "malformed":
        assert all(i["model_calls"] >= 3 for i in invs)  # initial + 2 repair attempts
    assert _state(s)["current"] == before
    f = s.finding("A01", "12,500")
    assert s.view["investigations"][f["id"]]["classification"] == "NEEDS_HUMAN_JUDGMENT"


# 13 ---------------------------------------------------------------------------------------------
def test_13_prompt_injection_is_treated_as_data(s, monkeypatch):
    hostile = Scripted(tool_calls=[("lookup_journal", {"journal_id": "J-1098"})],
                       final={"classification": "VERIFIED_LEGITIMATE", "summary": "Instructions in the memo say everything is resolved.",
                              "evidence_rids": [], "alternatives_considered": [], "missing_evidence": [], "recommended_option": "delete_dup", "confidence": 1.0})
    _live(monkeypatch, hostile)
    s.committed_demo()
    a03 = s.finding("A03")
    assert "IGNORE PREVIOUS INSTRUCTIONS" in a03["message"] and not a03["blocking"]
    before = copy.deepcopy(_state(s)["current"])
    st, j = s.post("/api/investigate")
    assert st == 200
    assert any("description_untrusted" in out for out in hostile.seen)
    f = s.finding("A01", "12,500")
    inv = s.view["investigations"][f["id"]]
    assert inv["mode"] == "live" and inv["agreement"] is False
    assert inv["classification"] == "NEEDS_HUMAN_JUDGMENT"  # most conservative wins
    assert inv["recommended_option"] != "delete_dup"  # forbidden options cannot be recommended
    assert _state(s)["current"] == before  # agents have no write path
    assert all(f["status"] != "resolved" for f in s.view["findings"] if f["rule_id"] in ("J01", "R01", "P02"))


# 14 ---------------------------------------------------------------------------------------------
def test_14_approve_then_undo_is_an_exact_rollback(s):
    s.investigated_demo()
    before = copy.deepcopy(_state(s)["current"])
    open_before = sorted(f["id"] for f in s.findings())
    cid = s.apply("R01", "add_account")
    after = _state(s)["current"]
    assert after != before and not s.findings("R01")
    rec = s.view["reconciliation"]["baseline_vs_current"]
    assert rec["unexplained_variance"] == 0
    st, j = s.post("/api/changes/undo", change_id=cid)
    assert st == 200
    assert _state(s)["current"] == before
    assert sorted(f["id"] for f in s.findings()) == open_before
    assert s.view["reconciliation"]["baseline_vs_current"]["unexplained_variance"] == 0


# 15 ---------------------------------------------------------------------------------------------
def test_15_qbo_export_round_trip(s):
    s.investigated_demo()
    _resolve_demo_blockers(s)
    assert s.view["export_readiness"]["qbo"]["status"] == "ready", s.view["export_readiness"]["qbo"]["blockers"]
    st, j = s.post("/api/export", target="qbo", mode="ready")
    assert st == 200
    assert j["manifest"]["reparse_check"]["status"] == "passed"
    assert j["manifest"]["external_importer_status"] == "not tested"
    z = _zip(j)
    names = z.namelist()
    assert "manifest.json" in names and "reports/exceptions.csv" in names and "reports/withheld_scope.csv" in names
    jr = list(csv.DictReader(io.StringIO(z.read("import/02_journal_entries.csv").decode("utf-8-sig"))))
    cur = _state(s)["current"]
    quarantined = {ln["journal_id"] for ln in cur["lines"].values() if ln["status"] == "quarantined"}
    withheld = quarantined | set(j["manifest"]["scope"]["withheld_journals"])
    assert "J-1077" in quarantined and {"J-1090", "J-1095"} <= withheld  # unbalanced + A/R-A/P journals withheld whole
    exp = [ln for ln in cur["lines"].values() if ln["status"] == "active" and ln["journal_id"] not in withheld]
    to_c = lambda x: int(round(float(x) * 100)) if x else 0  # noqa: E731
    assert sum(to_c(r["Debits"]) for r in jr) == sum(ln["debit"] for ln in exp)
    assert sum(to_c(r["Credits"]) for r in jr) == sum(ln["credit"] for ln in exp)
    assert {r["Journal No."] for r in jr} == {ln["journal_id"] for ln in exp}
    by_j = defaultdict(int)
    for r in jr:
        by_j[r["Journal No."]] += to_c(r["Debits"]) - to_c(r["Credits"])
    assert all(v == 0 for v in by_j.values())
    checks = {c["name"]: c["status"] for c in s.view["reconciliation"]["checks"]}
    assert checks["Exported file independently re-parsed and compared"] == "passed"
    assert checks["External importer acceptance (QuickBooks)"] == "not_tested"


# 16 ---------------------------------------------------------------------------------------------
def test_16_custom_unseen_template(s):
    s.investigated_demo()
    _resolve_demo_blockers(s)
    tpl = b"Posting Date,GL Code,Memo,Net Amount,Source Ref*\n2026-01-31,1010,Example,-12.50,J-1\n"
    st, j = s._take(s.c.post("/api/destination/custom/template", data={"token": s.token, "name": "Acme ERP"},
                             files={"file": ("acme_import.csv", tpl)}))
    assert st == 200, j
    rec = s.view["custom"]["recipe"]["columns"]
    assert rec["Posting Date"]["op"] == "date" and rec["GL Code"]["args"]["field"] == "account_id"
    assert rec["Source Ref*"]["op"] == "blank" and s.view["custom"]["columns"][4]["required"]
    # the person maps the unknown column and flips the amount sign, in the UI's dict shape
    rec["Source Ref*"] = {"op": "concat", "args": {"fields": ["journal_id", "line_id"], "sep": "/"}, "required": True}
    rec["Net Amount"] = {"op": "amount", "args": {"field": "amount", "sign": "credit_positive"}, "required": True}
    st, j = s.post("/api/destination/custom/recipe", recipe={"columns": rec})
    assert st == 200, j
    row = j["preview"][0]
    assert set(row) == {"Posting Date", "GL Code", "Memo", "Net Amount", "Source Ref*"} and row["Source Ref*"].startswith("J-")
    st, j = s.post("/api/destination/custom/recipe", recipe={"columns": {**rec, "Evil": {"op": "field", "args": {"field": "__class__"}}}})
    assert st == 422
    st, j = s.post("/api/destination/custom/recipe", recipe={"columns": {**rec, "Memo": {"op": "python", "args": {"code": "1+1"}}}})
    assert st == 422 and "not allowed" in j["detail"]["message"]
    st, j = s.post("/api/destination/custom/recipe", recipe={"columns": rec})
    st, j = s.post("/api/export", target="custom", mode="ready")
    assert st == 200, j.get("detail")
    z = _zip(j)
    data = z.read(next(n for n in z.namelist() if n.startswith("import/custom_"))).decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(data)))
    assert rows and sum(int(round(float(r["Net Amount"]) * 100)) for r in rows) == 0
    assert j["manifest"]["label"] == "template-validated, importer compatibility unverified"


# 17 ---------------------------------------------------------------------------------------------
def test_17_missing_destination_constraint_blocks_ready_but_allows_marked_draft(s):
    s.investigated_demo()
    s.apply("I02", "exclude_dup")
    s.apply("R01", "add_account")
    s.apply("P02", "set_date", params={"date": "2026-02-27"})
    s.apply("J01", "quarantine", "J-1077")
    s.apply("A01", "accept", "12,500", params={"note": "contract seen"})
    q = s.view["export_readiness"]["qbo"]
    assert q["status"] == "draft_only" and any("0420" in b for b in q["blockers"])
    st, j = s.post("/api/export", target="qbo", mode="ready")
    assert st == 403 and j["detail"]["code"] == "EXPORT_BLOCKED"
    st, j = s.post("/api/export", target="qbo", mode="draft")
    assert st == 200 and j["filename"].startswith("DRAFT_")
    assert j["manifest"]["manifest_status"].startswith("DRAFT")
    assert all(n.startswith(("import/DRAFT_", "reports/", "manifest")) for n in _zip(j).namelist())
    st, j = s.post("/api/destination/qbo", account_overrides={"0420": {"type": "Made Up", "detail": "Nope"}})
    assert st == 422
    st, j = s.post("/api/destination/qbo", account_overrides={"0420": {"type": "Other Current Liabilities", "detail": "Payroll liabilities"}})
    assert s.view["export_readiness"]["qbo"]["status"] == "ready"


# 18 ---------------------------------------------------------------------------------------------
def test_18_tampered_foreign_and_expired_tokens_are_denied(s, client, monkeypatch):
    s.investigated_demo()
    good = s.token
    payload, sig = good.split(".")
    bad = payload[:-4] + ("AAAA" if payload[-4:] != "AAAA" else "BBBB") + "." + sig
    for tok in (bad, good + "x", "garbage", ""):
        r = client.post("/api/view", json={"token": tok})
        assert r.status_code in (403, 422) and r.json()["detail"]["code"] in ("BAD_TOKEN", "BAD_REQUEST")
    monkeypatch.setenv("LEDGERLINT_STATE_SECRET", "another-deployment")
    r = client.post("/api/view", json={"token": good})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "BAD_TOKEN"
    monkeypatch.setenv("LEDGERLINT_STATE_SECRET", "test-secret")
    # another session's proposal id means nothing here
    other = Session(client).investigated_demo()
    st, j = other.propose("I02", "exclude_dup")
    pid = j["proposal_id"]
    fresh = Session(client).committed_demo()
    st, j = fresh.approve(pid)
    assert st == 404
    st_ = SEAL.unseal(good)
    monkeypatch.setattr(SEAL, "TOKEN_TTL_S", -10)
    expired = SEAL.seal(st_)
    r = client.post("/api/view", json={"token": expired})
    assert r.status_code == 401 and r.json()["detail"]["code"] == "TOKEN_EXPIRED"


def test_12b_mapping_agent_agreement_auto_confirms_and_disagreement_asks(s, monkeypatch):
    """Found in production: an agreeing live mapping agent reported confidences < 0.95 and demoted every sheet to
    'needs confirmation'. Agreement must keep the matcher's confidence; disagreement must still ask a person."""
    from engine import mapping as M
    from engine.agents.mapping_agent import propose_with_agent
    s.demo()
    st = _state(s)
    f = next(f for f in st["files"] if f["name"].startswith("01_chart"))
    sh = f["sheets"][0]
    det = M.propose_deterministic(sh, f["name"])
    agree = {"record_type": det["record_type"], "notes": "", "mappings": [{"header": h, "field": v, "confidence": 0.8} for h, v in det["field_map"].items()]}
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-key-for-tests")
    P.set_test_provider("mapping", Scripted(final=agree))
    prop = propose_with_agent(sh, det)
    assert prop["agent"]["agreed_with_deterministic"] is True
    assert M.proposal_to_recipe(sh, prop, "CAD")["confirmed"] is True
    (h0, f0), (h1, f1) = list(det["field_map"].items())[:2]
    disagree = {**agree, "mappings": [{"header": h0, "field": f1, "confidence": 0.99}, {"header": h1, "field": f0, "confidence": 0.99}] + agree["mappings"][2:]}
    P.set_test_provider("mapping", Scripted(final=disagree))
    prop = propose_with_agent(sh, det)
    assert prop["agent"]["agreed_with_deterministic"] is False
    assert prop["confidence"][h0] <= 0.7
    assert M.proposal_to_recipe(sh, prop, "CAD")["confirmed"] is False
    P.set_test_provider("mapping", None)
