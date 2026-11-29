"""Rule unit tests, intake hardening, verifier invariants and provider adapters (mocked transports)."""
import io
import json
import zipfile
from types import SimpleNamespace

import pytest

from conftest import Session
from engine import session as S
from engine.agents import provider as P
from engine.agents.verifier import combine, deterministic_verify
from engine.destinations.package import sanitize_report_cell
from engine.intake import IntakeError, parse_upload

COA = "Account Number,Account Name,Type,Parent\n1010,Chequing,Asset,\n2000,Accounts Payable,Liability,\n3000,Owner Equity,Equity,\n4000,Sales,Revenue,\n5000,Rent,Expense,\n"
GL_HDR = "Journal,Line,Date,Account,Description,Debit,Credit\n"


def committed(files: dict, period=("2026-01-01", "2026-03-31")):
    st = S.new_state()
    st["settings"]["period_start"], st["settings"]["period_end"] = period
    S.add_files(st, [(n, d.encode()) for n, d in files.items()])
    pending = [sh["name"] for f in st["files"] for sh in f["sheets"] if not st["recipes"][sh["sheet_id"]]["confirmed"]]
    assert not pending, f"test fixture needs confirmation: {pending} {[st['mapping_proposals'][k]['needs'] for k in st['recipes']]}"
    S.commit(st)
    return st


def rules(st):
    return {f["rule_id"] for f in st["findings"]}


def gl(*rows):
    return GL_HDR + "".join(",".join(map(str, r)) + "\n" for r in rows)


BAL = [("J1", 1, "2026-01-05", 1010, "Sale", "100.00", ""), ("J1", 2, "2026-01-05", 4000, "Sale", "", "100.00")]


def test_clean_ledger_raises_no_blocking_findings():
    st = committed({"coa.csv": COA, "gl.csv": gl(*BAL)})
    assert not [f for f in st["findings"] if f["blocking"]]


def test_journal_rules_unbalanced_single_line_zero_line():
    st = committed({"coa.csv": COA, "gl.csv": gl(*BAL, ("J2", 1, "2026-01-06", 5000, "Rent", "50.00", ""), ("J2", 2, "2026-01-06", 1010, "Rent", "", "40.00"),
                                                 ("J3", 1, "2026-01-07", 5000, "Lonely", "0.00", ""), ("J4", 1, "2026-01-08", 5000, "Zero", "0.00", ""),
                                                 ("J4", 2, "2026-01-08", 1010, "Zero", "", "0.00"))})
    r = rules(st)
    assert {"J01", "J02", "J04", "C03"} <= r
    j01 = next(f for f in st["findings"] if f["rule_id"] == "J01")
    assert j01["blocking"] and j01["amount_cents"] == 1000


def test_parse_rules_both_sides_negative_and_invalid_date():
    many = [(f"K{i}", n, f"2026-01-{10 + i:02d}", acct, "Sale", dr, cr) for i in range(12) for n, acct, dr, cr in ((1, 1010, "1.00", ""), (2, 4000, "", "1.00"))]
    st = committed({"coa.csv": COA, "gl.csv": gl(*BAL, *many, ("J2", 1, "2026-01-06", 5000, "x", "10.00", "10.00"), ("J2", 2, "2026-01-06", 1010, "x", "-10.00", ""),
                                                 ("J3", 1, "2026-02-30", 5000, "x", "5.00", ""), ("J3", 2, "2026-02-30", 1010, "x", "", "5.00"))})
    assert {"P07", "P08", "P02"} <= rules(st)


def test_hierarchy_and_reference_rules():
    coa = COA + "1100,Sub of missing,Asset,1999\n1200,Loop A,Asset,1201\n1201,Loop B,Asset,1200\n"
    st = committed({"coa.csv": coa, "gl.csv": gl(*BAL, ("J2", 1, "2026-01-06", 6100, "x", "5.00", ""), ("J2", 2, "2026-01-06", 1010, "x", "", "5.00"))})
    assert {"R01", "R02", "R03"} <= rules(st)


def test_scope_rule_out_of_period():
    st = committed({"coa.csv": COA, "gl.csv": gl(*BAL, ("J2", 1, "2026-05-06", 5000, "x", "5.00", ""), ("J2", 2, "2026-05-06", 1010, "x", "", "5.00"))})
    assert "S01" in rules(st)


def test_trial_balance_rules():
    tb = "Account,Account Name,Debit,Credit\n1010,Chequing,100.00,\n4000,Sales,,90.00\n"
    st = committed({"coa.csv": COA, "gl.csv": gl(*BAL), "tb.csv": tb})
    assert {"C02", "C01"} <= rules(st)


def test_benford_is_not_applicable_to_small_samples():
    st = committed({"coa.csv": COA, "gl.csv": gl(*BAL)})
    assert "A06" not in rules(st)
    assert "A06" in st["not_applicable"]  # too few amounts for a first-digit test: reported as not applicable, not as passed


def test_normal_balance_rule():
    st = committed({"coa.csv": COA, "gl.csv": gl(("J1", 1, "2026-01-05", 4000, "Refund", "100.00", ""), ("J1", 2, "2026-01-05", 1010, "Refund", "", "100.00"))})
    assert "A04" in rules(st)


def test_report_cells_are_neutralised_against_csv_injection():
    for v in ("=HYPERLINK(\"x\")", "+1+1", "-2+3", "@SUM(A1)"):
        assert sanitize_report_cell(v).startswith("'")
    assert sanitize_report_cell("Plain text") == "Plain text"


def test_intake_rejects_macro_workbooks_and_oversized_input():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("xl/vbaProject.bin", b"\x00" * 10)
        z.writestr("xl/workbook.xml", "<workbook/>")
    with pytest.raises(IntakeError):
        parse_upload("f1", "book.xlsx", buf.getvalue())
    with pytest.raises(IntakeError):
        parse_upload("f2", "big.csv", b"a,b\n" + b"1,2\n" * 1_200_000)


def test_deterministic_verifier_catches_amount_edits_and_cannot_be_overridden():
    det = deterministic_verify("RECLASSIFY_LINE_ACCOUNT", {}, {"r1": {"debit": 100, "credit": 0}}, {"r1": {"debit": 120, "credit": 0}},
                               [{"account_id": "5000", "debit_delta": 20, "credit_delta": 0}], [], None)
    assert det["verdict"] == "fail" and any(r.startswith("AMOUNT_EDITED") for r in det["reasons"])
    assert combine(det, {"verdict": "pass"}) == "fail"
    ok = deterministic_verify("EXCLUDE_DUPLICATE_REPRESENTATION", {}, {"r1": {"debit": 1, "status": "active"}}, {"r1": {"debit": 1, "status": "excluded"}}, [], [], None)
    assert combine(ok, {"verdict": "escalate"}) == "escalate" and combine(ok, None) == "pass"


# ------------------------------------------------------------------ live path with scripted agents

class Agree(P.Provider):
    model = "fake-agree"

    def __init__(self, verdict="pass"):
        self.calls, self.verdict = 0, verdict

    def structured(self, system, user, schema, max_tokens=2000):
        self.calls += 1
        if "verdict" in json.dumps(schema):
            return {"verdict": self.verdict, "reason_codes": ["SCRIPTED"], "explanation": "scripted verifier"}
        raise P.ProviderError("API status 503")

    def tool_loop(self, system, user, tools, execute, final_schema, max_steps=6):
        self.calls += 1
        u = json.loads(user)
        out, ev = execute("lookup_journal", {"journal_id": "J-1023"})
        opts = [o["option_id"] for o in u["candidate_options"] if o["risk"] != "forbidden"]
        return {"classification": "SAFE_REPRESENTATION_FIX" if u["finding"]["rule_id"] == "I02" else "NEEDS_HUMAN_JUDGMENT",
                "summary": "scripted", "evidence_rids": ev[:3], "alternatives_considered": ["genuine second purchase"],
                "missing_evidence": [], "recommended_option": opts[0] if opts else "", "confidence": 0.9}, [{"tool": "lookup_journal", "args": {}, "result": out[:100], "evidence": ev}]


def test_live_agents_agree_and_verifier_objection_needs_written_override(client, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    P.set_test_provider("mapping", Agree())
    P.set_test_provider("investigator", Agree())
    P.set_test_provider("verifier", Agree(verdict="fail"))
    s = Session(client).investigated_demo()
    f = s.finding("I02")
    inv = s.view["investigations"][f["id"]]
    assert inv["mode"] == "live" and inv["agreement"] is True and inv["model"] == "fake-agree"
    assert any(d["type"] == "INVESTIGATION_RESOLUTION" and d["actor"] == "agent:investigator" for d in s.view["decisions"])
    st, j = s.propose("I02", "exclude_dup")
    p = s.proposal(j["proposal_id"])
    assert p["verification"]["deterministic"]["verdict"] == "pass" and p["verification"]["agent"]["verdict"] == "fail" and p["verification"]["final"] == "fail"
    st, j2 = s.approve(p["id"])
    assert st == 403 and j2["detail"]["code"] == "OVERRIDE_REASON_REQUIRED"
    st, j2 = s.approve(p["id"], override_reason="Both copies share the same source row hash; overlapping export confirmed")
    assert st == 200
    assert any("VERIFIER_OVERRIDDEN" in d["reason_codes"] for d in s.view["decisions"])


# ------------------------------------------------------------------ provider adapters (no network)

def test_openai_compatible_adapter_tool_loop_over_mock_transport():
    import httpx2
    sent = []

    def handler(req):
        body = json.loads(req.content)
        sent.append(body)
        if len(sent) == 1:
            return httpx2.Response(200, json={"choices": [{"message": {"content": None, "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "lookup_journal", "arguments": json.dumps({"journal_id": "J-1"})}}]}}]})
        return httpx2.Response(200, json={"choices": [{"message": {"content": json.dumps({"ok": True})}}]})

    prov = P.OpenAICompatProvider("qwen/qwen3.8-27b", base_url="https://openrouter.ai/api/v1", api_key="k", transport=httpx2.MockTransport(handler))
    calls = []
    final, transcript = prov.tool_loop("sys", "user", [{"name": "lookup_journal", "description": "d", "parameters": {"type": "object", "properties": {}}}],
                                       lambda n, a: (calls.append((n, a)) or json.dumps({"rows": []}), ["r1"]), {"type": "object"}, max_steps=6)
    assert final == {"ok": True} and calls == [("lookup_journal", {"journal_id": "J-1"})] and transcript[0]["evidence"] == ["r1"]
    assert sent[0]["response_format"]["type"] == "json_schema" and sent[0]["provider"] == {"require_parameters": True}
    assert sent[0]["tool_choice"] == "required" and sent[1]["tool_choice"] == "auto"  # must check evidence before concluding
    assert sent[1]["messages"][-1] == {"role": "tool", "tool_call_id": "c1", "content": json.dumps({"rows": []})}


def test_openai_compatible_adapter_maps_failures_to_provider_error():
    import httpx2
    for resp in (httpx2.Response(500, json={}), httpx2.Response(200, json={"choices": [{"message": {"content": "not json"}}]}), httpx2.Response(200, json={"nope": 1})):
        prov = P.OpenAICompatProvider("m", base_url="https://example.invalid/v1", api_key="k", transport=httpx2.MockTransport(lambda req, r=resp: r))
        with pytest.raises(P.ProviderError):
            prov.structured("s", "u", {"type": "object"})


def test_anthropic_adapter_parses_tool_use_then_structured_answer(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake")
    prov = P.AnthropicProvider("claude-sonnet-5-5")
    seen = []
    replies = [SimpleNamespace(stop_reason="tool_use", content=[SimpleNamespace(type="tool_use", id="t1", name="tb_compare", input={"account_id": "2100"})]),
               SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=json.dumps({"classification": "NEEDS_HUMAN_JUDGMENT"}))])]

    def create(**kw):
        seen.append(kw)
        return replies[len(seen) - 1]

    monkeypatch.setattr(prov.client.messages, "create", create)
    final, transcript = prov.tool_loop("sys", "u", [{"name": "tb_compare", "description": "d", "parameters": {"type": "object", "properties": {}}}],
                                       lambda n, a: (json.dumps({"diff": -13000}), ["tb:1"]), {"type": "object"})
    assert final["classification"] == "NEEDS_HUMAN_JUDGMENT" and transcript[0]["tool"] == "tb_compare"
    assert seen[0]["model"] == "claude-sonnet-5-5" and seen[0]["tools"][0]["strict"] is True
    assert seen[0]["output_config"]["format"]["type"] == "json_schema"
    assert seen[0]["tool_choice"] == {"type": "any"} and seen[1]["tool_choice"] == {"type": "auto"}
    assert seen[1]["messages"][-1]["content"][0]["type"] == "tool_result"


def test_investigator_context_is_rich_but_bounded_and_pseudonymised(client, monkeypatch):
    seen = []

    class Capture(Agree):
        def tool_loop(self, system, user, tools, execute, final_schema, max_steps=6):
            seen.append(json.loads(user))
            return super().tool_loop(system, user, tools, execute, final_schema, max_steps)

    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    P.set_test_provider("mapping", Agree())
    P.set_test_provider("investigator", Capture())
    P.set_test_provider("verifier", Agree())
    s = Session(client).committed_demo()
    f = s.finding("A01", "12,500")
    st, j = s.post("/api/investigate", finding_ids=[f["id"]])
    assert st == 200 and len(seen) == 1
    u = seen[0]
    assert "Duplicate-payment testing" in u["rule"]["source"] and u["rule"]["basis_type"] == "heuristic"
    assert u["evidence_already_gathered"] and set(u["classifications"]) >= {"VERIFIED_LEGITIMATE", "NEEDS_HUMAN_JUDGMENT"}
    assert all(o["risk"] != "forbidden" for o in u["candidate_options"])  # forbidden actions are never offered to the model
    assert "Northwind" not in u["finding"]["message"] and u["party"].startswith("Party-")
    assert "playbook" not in json.dumps(u).lower()  # the deterministic conclusion is withheld so agreement is independent
    assert len(json.dumps(u)) < 12000
