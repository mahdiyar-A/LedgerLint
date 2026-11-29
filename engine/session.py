"""Session orchestrator — a plain-code state machine over the stateless session.

uploaded -> mapped -> inspected -> review -> reconciled -> exported.
Upstream changes (files, mapping) invalidate downstream work and say so in
the audit trail. Every function mutates the state dict in place.
"""
from __future__ import annotations

import base64
import copy
import json
import secrets
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timezone

from . import mapping as M
from .agents import investigator as INV
from .agents.mapping_agent import propose_with_agent
from .agents.provider import ai_status
from .agents.tools import Tools
from .agents.verifier import agent_verify, combine, deterministic_verify
from .intake import IntakeError, parse_upload
from .policy import CHANGE_TYPES, PolicyError, affected_rids, apply_change, evaluate, monetary_impact, records_hash, undo_snapshot
from .reconcile import reconcile
from .rules import REGISTRY, catalog, run_rules
from .schema import CATEGORIES
from .util import fmt_cents, short_hash

MAX_FILES = 12
INVESTIGATION_DEADLINE_S = 50


class SessionError(Exception):
    def __init__(self, code, message, status=400, extra=None):
        super().__init__(message)
        self.code, self.status, self.extra = code, status, extra or {}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_state(demo=False) -> dict:
    return {"v": 1, "session_id": secrets.token_urlsafe(9), "created": now(), "demo": demo, "seq": 0,
            "settings": {"period_start": None, "period_end": None, "currency": "CAD", "entity": "", "ai_consent": bool(demo)},
            "stage": "empty", "files": [], "recipes": {}, "mapping_proposals": {}, "validations": {}, "mapping_version": 0,
            "baseline": None, "current": None, "findings": [], "executed": [], "not_applicable": [], "investigations": {},
            "proposals": {}, "changes": [], "decisions": [], "audit": [], "finding_states": {}, "resolved_log": {},
            "classified": [], "qbo": {"date_format": "DD/MM/YYYY", "overrides": {}}, "custom": None, "exports": [],
            "export_lineage": {}, "last_reparse": None}


def nid(state, prefix):
    state["seq"] += 1
    return f"{prefix}-{state['seq']}"


def audit(state, actor, action, detail):
    state["audit"].append({"ts": now(), "actor": actor, "action": action, "event": action, "detail": detail, "summary": detail})


def decide(state, dtype, actor, model, subject, outcome, summary, confidence=None, evidence=(), alternatives=(), policy_verdict="n/a", reasons=(), input_version=""):
    d = {"id": nid(state, "D"), "type": dtype, "ts": now(), "actor": actor, "model": model, "input_version": input_version or data_version(state),
         "subject": subject, "outcome": outcome, "confidence": confidence, "evidence": list(evidence)[:20], "alternatives": list(alternatives)[:6],
         "policy_verdict": policy_verdict, "reason_codes": list(reasons)[:8], "summary": summary}
    state["decisions"].append(d)
    return d


def data_version(state):
    return short_hash([state.get("mapping_version"), len(state.get("changes", [])), sum(1 for c in state.get("changes", []) if c.get("undone"))], 10)


def ai_on(state):
    return bool(state["settings"].get("ai_consent")) and ai_status()["available"]


def _sheet(state, sid):
    for f in state["files"]:
        for sh in f["sheets"]:
            if sh["sheet_id"] == sid:
                return f, sh
    raise SessionError("NOT_FOUND", f"sheet {sid} not found", 404)


def invalidate_downstream(state, why):
    had = bool(state.get("baseline"))
    state.update(baseline=None, current=None, findings=[], investigations={}, proposals={}, finding_states={}, resolved_log={}, export_lineage={}, last_reparse=None)
    if state["changes"]:
        audit(state, "system", "invalidate", f"{len(state['changes'])} applied change(s) and all approvals invalidated: {why}")
    state["changes"] = []
    if had:
        audit(state, "system", "invalidate", f"inspection results cleared: {why}")
    state["stage"] = "uploaded" if state["files"] else "empty"


# ------------------------------------------------------------------ files & mapping

def add_files(state, uploads: list[tuple[str, bytes]]):
    if len(state["files"]) + len(uploads) > MAX_FILES:
        raise SessionError("TOO_MANY_FILES", f"at most {MAX_FILES} files per session", 413)
    new_sheets = []
    for name, data in uploads:
        fid = nid(state, "f").replace("-", "")
        try:
            f = parse_upload(fid, name, data)
        except IntakeError as e:
            raise SessionError(e.code, f"{name}: {e}", 422)
        state["files"].append(f)
        new_sheets += [sh["sheet_id"] for sh in f["sheets"]]
        audit(state, "human", "upload", f"{name} ({f['kind']}, {f['size']} bytes, sha256 {f['sha256'][:12]}…, {len(f['sheets'])} sheet(s))")
    if state.get("baseline"):
        invalidate_downstream(state, "new files added")
    state["stage"] = "uploaded"
    propose(state, new_sheets)


def remove_file(state, file_id):
    before = len(state["files"])
    state["files"] = [f for f in state["files"] if f["file_id"] != file_id]
    if len(state["files"]) == before:
        raise SessionError("NOT_FOUND", "file not found", 404)
    for k in [k for k in state["recipes"] if k.startswith(file_id + "s")]:
        state["recipes"].pop(k, None)
        state["mapping_proposals"].pop(k, None)
        state["validations"].pop(k, None)
    audit(state, "human", "remove_file", file_id)
    invalidate_downstream(state, "file removed")


MAPPING_DEADLINE_S = 20


def _agent_proposals(jobs):
    """Run the mapping agent on every sheet in parallel; a sheet past the deadline keeps its deterministic proposal."""
    out = {}
    ex = ThreadPoolExecutor(max_workers=8)
    try:
        futs = {ex.submit(propose_with_agent, sh, det): sh["sheet_id"] for sh, det in jobs}
        done, not_done = wait(futs, timeout=MAPPING_DEADLINE_S)
        for fu in done:
            try:
                out[futs[fu]] = fu.result()
            except Exception as e:
                out[futs[fu]] = {"_error": f"agent error: {type(e).__name__}"}
        for fu in not_done:
            out[futs[fu]] = {"_error": "mapping agent exceeded the time budget"}
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
    return out


def propose(state, sheet_ids=None):
    use_ai = ai_on(state)
    jobs = []
    for f in state["files"]:
        for sh in f["sheets"]:
            if sheet_ids is None or sh["sheet_id"] in sheet_ids:
                jobs.append((f, sh, M.propose_deterministic(sh, f["name"])))
    M.assign_tb_roles([(f["name"], sh, det) for f, sh, det in jobs if det["record_type"] == "trial_balance"])
    agent = _agent_proposals([(sh, det) for _, sh, det in jobs]) if use_ai else {}
    for f, sh, det in jobs:
        prop = agent.get(sh["sheet_id"], det) if use_ai else det
        if prop is not det and det.get("tb_role") and prop.get("record_type") == "trial_balance":
            prop["tb_role"] = det["tb_role"]
            if any("Several trial balances" in n for n in det.get("needs", [])):
                prop.setdefault("needs", []).extend(n for n in det["needs"] if "Several trial balances" in n)
        if "_error" in prop:
            prop = {**det, "agent": {"mode": "fallback", "model": "", "notes": prop["_error"] + "; deterministic proposal shown", "agreed_with_deterministic": None}}
        state["mapping_proposals"][sh["sheet_id"]] = prop
        recipe = M.proposal_to_recipe(sh, prop, state["settings"]["currency"])
        if prop.get("source") == "agent:mapping" and not (prop.get("agent") or {}).get("agreed_with_deterministic"):
            recipe["confirmed"] = False
        state["recipes"][sh["sheet_id"]] = recipe
        v = M.validate_recipe(sh, recipe)
        if not v["ok"]:
            recipe["confirmed"] = False
        state["validations"][sh["sheet_id"]] = v
        ag = prop.get("agent") or {}
        decide(state, "INPUT_MAPPING", "agent:mapping" if ag.get("mode") == "live" else "system", ag.get("model") or "deterministic",
               sh["sheet_id"], "auto_confirmed" if recipe["confirmed"] else "needs_confirmation",
               f"{f['name']} / {sh['name']}: proposed {prop['record_type']} with {len(prop['field_map'])} mapped column(s)"
               + ("; auto-confirmed (all confidences ≥ 0.95, nothing ambiguous)" if recipe["confirmed"] else f"; needs a person: {'; '.join(prop.get('needs') or ['validation incomplete'])}"),
               confidence=min(list(prop["confidence"].values()) + [prop["record_type_confidence"]]) if prop["confidence"] else prop["record_type_confidence"],
               alternatives=[k for k in M.RECORD_TYPES if k != prop["record_type"]][:3],
               policy_verdict="allowed" if recipe["confirmed"] else "requires_approval",
               reasons=["THRESHOLD_0.95_MET" if recipe["confirmed"] else "BELOW_THRESHOLD_OR_AMBIGUOUS"] + (["AGENT_DETERMINISTIC_DISAGREE"] if ag.get("agreed_with_deterministic") is False else []))


def update_recipe(state, sheet_id, recipe):
    f, sh = _sheet(state, sheet_id)
    allowed = {"record_type", "header_row", "field_map", "ignored", "date_format", "sign_convention", "currency", "confirmed", "tb_role"}
    r = {k: v for k, v in (recipe or {}).items() if k in allowed}
    if r.get("record_type") == "trial_balance":
        r["tb_role"] = r.get("tb_role") or "closing"
        if r["tb_role"] not in ("closing", "opening", "interim"):
            raise SessionError("BAD_RECIPE", "tb_role must be closing, opening or interim", 422)
    else:
        r.pop("tb_role", None)
    hr = int(r.get("header_row", sh["header_row"]))
    if hr != sh["header_row"]:
        if not 0 <= hr < min(len(sh["rows"]), 30):
            raise SessionError("BAD_HEADER_ROW", "header row out of range", 422)
        from .intake import build_sheet
        rebuilt = build_sheet(sh["file_id"], int(sh["sheet_id"].rsplit("s", 1)[1]), sh["name"], sh["rows"], sh["notes"], hr)
        sh.update({k: rebuilt[k] for k in ("header_row", "headers", "duplicate_headers", "row_classes")})
    r["header_row"] = sh["header_row"]
    r.setdefault("field_map", {})
    r["field_map"] = {k: v for k, v in r["field_map"].items() if v}
    r.setdefault("currency", state["settings"]["currency"])
    r["source"] = "human"
    r["confidence"] = {k: 1.0 for k in r["field_map"]}
    r["questions"] = []
    v = M.validate_recipe(sh, r)
    r["confirmed"] = bool(r.get("confirmed", True)) and v["ok"]
    state["recipes"][sheet_id] = r
    state["validations"][sheet_id] = v
    decide(state, "INPUT_MAPPING", "human", "n/a", sheet_id, "confirmed" if r["confirmed"] else "invalid",
           f"{f['name']} / {sh['name']}: person set {r['record_type']}" + (f", sign convention {r.get('sign_convention')}" if r.get("sign_convention") else "")
           + ("" if v["ok"] else f"; validation errors: {'; '.join(v['errors'][:3])}"),
           confidence=1.0 if v["ok"] else None, policy_verdict="allowed" if v["ok"] else "blocked", reasons=["HUMAN_CONFIRMED" if v["ok"] else "VALIDATION_FAILED"])
    if state.get("baseline"):
        invalidate_downstream(state, f"mapping of {sh['name']} changed — commit again")


def commit(state):
    pending = []
    for f in state["files"]:
        for sh in f["sheets"]:
            r = state["recipes"].get(sh["sheet_id"])
            if r and r.get("record_type") == "ignore":
                continue  # ignored sheets are committable; their data rows are disclosed in record conservation
            if not r or not r.get("confirmed"):
                pending.append(f"{f['name']} / {sh['name']}")
    if not state["files"]:
        raise SessionError("NO_FILES", "upload files first", 422)
    if pending:
        raise SessionError("MAPPING_INCOMPLETE", "confirm the mapping for: " + "; ".join(pending), 422, {"pending": pending})
    if state.get("baseline"):
        invalidate_downstream(state, "mapping re-committed")
    for f in state["files"]:
        for sh in f["sheets"]:
            r = state["recipes"].get(sh["sheet_id"]) or {}
            if r.get("record_type") == "ignore":
                n = sum(1 for c in sh["row_classes"] if c["cls"] == "data")
                audit(state, "human" if r.get("source") == "human" else "system", "ignore_sheet",
                      f"{f['name']} / {sh['name']} ignored: {n} data row(s) excluded from canonical records and disclosed in record conservation")
    snap = M.build_snapshot(state["files"], state["recipes"])
    state["mapping_version"] += 1
    state["baseline"] = snap
    state["current"] = copy.deepcopy(snap)
    s = state["settings"]
    if not s.get("period_start"):
        ds = sorted(ln["date"] for ln in snap["lines"].values() if ln.get("date"))
        if ds:
            s["period_start"], s["period_end"] = ds[0][:8] + "01", _month_end(ds[-1])
            audit(state, "system", "period", f"period not declared; inferred {s['period_start']}..{s['period_end']} from ledger dates (change it in settings)")
    counts = {k: len(v) for k, v in snap.items()}
    audit(state, "system", "commit_mapping", f"mapping v{state['mapping_version']} committed; canonical records {counts}")
    inspect(state, auto_fix=True)


def _month_end(d):
    y, m = int(d[:4]), int(d[5:7])
    import calendar
    return f"{y:04d}-{m:02d}-{calendar.monthrange(y, m)[1]:02d}"


# ------------------------------------------------------------------ inspection

def _settings_for_rules(state):
    s = dict(state["settings"])
    s["_qbo_overrides"] = state["qbo"]["overrides"]
    return s


def run(state):
    findings, executed, na, ctx = run_rules(state["current"], _settings_for_rules(state), state["files"])
    return findings, executed, na, ctx


def inspect(state, auto_fix=False):
    if not state.get("current"):
        return
    findings, executed, na, ctx = run(state)
    prev = {f["id"]: f for f in state["findings"]}
    if auto_fix:
        prev.update({f["id"]: f for f in findings})
        for f in [f for f in findings if f["rule_id"] == "I05"]:
            fx = f["facts"]
            try:
                _apply_system(state, "TRIM_ID_WHITESPACE", {"rids": f["affected"], "field": fx["field"]}, f, 0.99)
            except PolicyError as e:
                decide(state, "CORRECTION_ACTION", "system", "deterministic", f["id"], "auto_fix_refused", f"Trim refused: {e}",
                       policy_verdict="blocked", reasons=[e.code])
        findings, executed, na, ctx = run(state)
    cur_ids = {f["id"] for f in findings}
    for fid, f in prev.items():
        if fid not in cur_ids and fid not in state["resolved_log"]:
            last = state["changes"][-1]["id"] if state["changes"] else None
            state["resolved_log"][fid] = {**f, "status": "auto_fixed" if state["changes"] and state["changes"][-1]["actor"] == "system" else "resolved", "resolved_by": last}
    for fid in list(state["resolved_log"]):
        if fid in cur_ids:
            state["resolved_log"].pop(fid)  # came back (e.g. after undo)
    by_id = {f["id"]: f for f in findings}
    for fid in list(state["investigations"]):
        inv = state["investigations"][fid]
        f = by_id.get(fid)
        if f and inv.get("finding_message") and inv["finding_message"] != f["message"]:
            state["investigations"].pop(fid)  # the finding's facts changed (e.g. explained by a withheld journal): old reasoning no longer applies
            audit(state, "system", "investigation_outdated", f"{fid} ({f['rule_id']}) changed after investigation; re-run agents if it still needs review")
    state["findings"] = findings
    state["executed"], state["not_applicable"] = executed, na
    for f in findings:
        if f["id"] not in state["classified"]:
            state["classified"].append(f["id"])
            decide(state, "FINDING_CLASSIFICATION", "system", "deterministic-rules", f["id"], f"{f['severity']}{'/blocking' if f['blocking'] else ''}",
                   f"{f['rule_id']} {f['title']}: {f['message'][:200]}", confidence=1.0, evidence=f["affected"][:10],
                   policy_verdict="blocked" if f["blocking"] else "n/a", reasons=[f["rule_id"], REGISTRY[f["rule_id"]].basis_type])
    if state["stage"] in ("uploaded", "mapped", "empty"):
        state["stage"] = "inspected"


def finding_status(state, f):
    fs = state["finding_states"].get(f["id"])
    if fs:
        return fs["status"]
    inv = state["investigations"].get(f["id"])
    if inv:
        c = inv["classification"]
        if c == "VERIFIED_LEGITIMATE":
            return "verified_legitimate"
        if c in ("NEEDS_HUMAN_JUDGMENT", "BLOCKED_BY_INVARIANT", "INSUFFICIENT_EVIDENCE"):
            return "needs_human"
    return "open"


def blocking_open(state):
    return [f for f in state["findings"] if f["blocking"] and finding_status(state, f) in ("open", "needs_human", "deferred")]


# ------------------------------------------------------------------ investigation

def investigate(state, finding_ids=None):
    if not state.get("current"):
        raise SessionError("NOT_INSPECTED", "commit the mapping first", 409)
    _, _, _, ctx = run(state)
    targets = [f for f in state["findings"] if f["investigable"] and (finding_ids is None or f["id"] in finding_ids)
               and finding_status(state, f) in ("open", "needs_human")]
    use_ai = ai_on(state)
    tools = Tools(ctx, state["findings"])
    results = {}
    ex = ThreadPoolExecutor(max_workers=6)
    try:
        futs = {ex.submit(INV.investigate, f, tools, state["findings"], use_ai): f for f in targets}
        done, not_done = wait(futs, timeout=INVESTIGATION_DEADLINE_S)
        for fu in done:
            f = futs[fu]
            try:
                results[f["id"]] = fu.result()
            except Exception as e:  # never let an agent failure mutate or crash the session
                inv = INV.investigate(f, tools, state["findings"], False)
                inv.update(mode="fallback", error=f"agent error: {type(e).__name__}")
                results[f["id"]] = inv
        for fu in not_done:
            f = futs[fu]
            inv = INV.investigate(f, tools, state["findings"], False)
            inv.update(mode="fallback", error="live agent exceeded the time budget; deterministic result shown, no records changed")
            results[f["id"]] = inv
    finally:
        ex.shutdown(wait=False, cancel_futures=True)  # a hung agent never holds the request
    for f in targets:
        inv = results[f["id"]]
        inv["finding_message"] = f["message"]
        state["investigations"][f["id"]] = inv
        actor = "agent:investigator" if inv["mode"] == "live" else "system"
        decide(state, "INVESTIGATION_RESOLUTION", actor, inv["model"], f["id"], inv["classification"], inv["summary"][:400],
               confidence=inv["confidence"], evidence=[e for c in inv["checks"] for e in c.get("evidence", [])][:20],
               alternatives=inv.get("alternatives_considered", []), policy_verdict="n/a",
               reasons=[inv["mode"].upper()] + (["AGREES_WITH_PLAYBOOK"] if inv.get("agreement") else (["DISAGREES_WITH_PLAYBOOK"] if inv.get("agreement") is False else [])))
        if inv["classification"] in ("NEEDS_HUMAN_JUDGMENT", "BLOCKED_BY_INVARIANT", "INSUFFICIENT_EVIDENCE"):
            decide(state, "HUMAN_ESCALATION", actor, inv["model"], f["id"], "escalated",
                   f"Needs a person: {', '.join(inv.get('missing_evidence') or []) or 'business judgment'}. Options: {', '.join(o['label'] for o in inv['options'])}",
                   confidence=inv["confidence"], policy_verdict="requires_approval", reasons=[inv["classification"]])
    audit(state, "system", "investigate", f"{len(targets)} finding(s) investigated ({'live AI' if use_ai else 'deterministic playbooks'})")
    state["stage"] = "review"
    return len(targets)


# ------------------------------------------------------------------ proposals / approvals

def _simulate(state, ctype, params):
    cur = state["current"]
    before_f = {f["id"]: f for f in state["findings"]}
    try:
        new, before, after = apply_change(cur, ctype, params, state["settings"])
    except PolicyError as e:
        return None, {}, {}, [], [], [], [], str(e), []
    findings, _, _, _ = run_rules(new, _settings_for_rules(state), state["files"])
    after_f = {f["id"]: f for f in findings}
    resolved = [fid for fid in before_f if fid not in after_f]
    introduced = [fid for fid in after_f if fid not in before_f]
    new_blocking = [fid for fid in introduced if after_f[fid]["blocking"] and after_f[fid]["severity"] in ("critical", "high")]
    detail = [{"id": x["id"], "rule_id": x["rule_id"], "title": x["title"], "blocking": x["blocking"], "message": x["message"][:160], "effect": "resolved"}
              for x in (before_f[i] for i in resolved)]
    detail += [{"id": x["id"], "rule_id": x["rule_id"], "title": x["title"], "blocking": x["blocking"], "message": x["message"][:160], "effect": "introduced"}
               for x in (after_f[i] for i in introduced)]
    return new, before, after, monetary_impact(cur, new), resolved, introduced, new_blocking, None, detail


def create_proposal(state, finding_id, option_id, params=None):
    inv = state["investigations"].get(finding_id)
    f = next((x for x in state["findings"] if x["id"] == finding_id), None)
    if not inv or not f:
        raise SessionError("NOT_FOUND", "finding has no investigation; run agents first", 404)
    o = next((x for x in inv["options"] if x["option_id"] == option_id), None)
    if not o:
        raise SessionError("NOT_FOUND", "option not found", 404)
    if o["action"] in ("DEFER", "REQUEST_EVIDENCE"):
        defer(state, finding_id, (params or {}).get("note") or o["description"], requested=o["action"] == "REQUEST_EVIDENCE")
        return None
    p = dict(o["params"])
    schema = o.get("params_schema") or {}
    for k, v in (params or {}).items():
        if k in schema:
            p[k] = v
    if o["action"] == "ACCEPT_AS_RECORDED":
        p["finding_id"] = finding_id
    return _make_proposal(state, o["action"], p, finding_id, o["label"], actor="human")


def _make_proposal(state, ctype, params, finding_id, label, actor="human"):
    pid = nid(state, "P")
    spec = CHANGE_TYPES.get(ctype, {})
    policy = evaluate(ctype, actor)
    rids = affected_rids(state["current"], ctype, params) if ctype in CHANGE_TYPES and not spec.get("forbidden") else []
    prop = {"id": pid, "finding_id": finding_id, "type": ctype, "label": label, "params": params, "actor": actor, "status": "proposed",
            "risk": spec.get("risk", "high"), "requires_approval": policy["verdict"] != "allowed", "affected": rids,
            "input_version": f"m{state['mapping_version']}:" + records_hash(state["current"], rids), "created": now(), "policy": policy,
            "simulation": {"monetary_impact": [], "new_findings": [], "resolved_findings": []}, "verification": None}
    if policy["verdict"] == "blocked":
        prop["status"] = "blocked"
        prop["verification"] = {"deterministic": {"verdict": "fail", "reasons": policy["reasons"]}, "agent": None, "final": "fail"}
    else:
        new, before, after, impact, resolved, introduced, new_blocking, err, detail = _simulate(state, ctype, params)
        prop["simulation"] = {"monetary_impact": impact, "new_findings": introduced, "resolved_findings": resolved, "error": err}
        det = deterministic_verify(ctype, params, before, after, impact, new_blocking, err)
        ag = agent_verify(ctype, params, before, after, impact, [d for d in detail if d["effect"] == "resolved"],
                          [d for d in detail if d["effect"] == "introduced"]) if ai_on(state) and not err else None
        prop["verification"] = {"deterministic": det, "agent": ag, "final": combine(det, ag)}
    state["proposals"][pid] = prop
    decide(state, "CORRECTION_ACTION", actor, (prop["verification"]["agent"] or {}).get("model", "deterministic") if prop["verification"] else "deterministic",
           pid, f"proposed:{prop['status']}", f"{label} ({ctype}) for {finding_id}; policy {policy['verdict']}; verification {prop['verification']['final']}",
           evidence=rids, policy_verdict=policy["verdict"], reasons=policy["reasons"][:2] + prop["verification"]["deterministic"]["reasons"][:3],
           input_version=prop["input_version"])
    audit(state, actor, "propose", f"{pid} {ctype} for {finding_id} -> {prop['status']}")
    return pid


def _is_stale(state, prop):
    return prop["input_version"] != f"m{state['mapping_version']}:" + records_hash(state["current"], prop["affected"])


def approve(state, pid, note="", override_reason=""):
    prop = state["proposals"].get(pid)
    if not prop:
        raise SessionError("NOT_FOUND", "proposal not found", 404)
    if prop["status"] == "blocked" or prop["policy"]["verdict"] == "blocked":
        decide(state, "CORRECTION_ACTION", "human", "n/a", pid, "approval_blocked", f"Approval attempted for a forbidden change ({prop['type']}); refused by policy even with human approval.",
               policy_verdict="blocked", reasons=prop["policy"]["reasons"])
        audit(state, "human", "approve_refused", f"{pid}: {prop['policy']['reasons'][0]}")
        raise SessionError("BLOCKED_BY_POLICY", f"{prop['label']}: {CHANGE_TYPES.get(prop['type'], {}).get('why', 'blocked')}", 403)
    if prop["status"] != "proposed":
        raise SessionError("NOT_PENDING", f"proposal is {prop['status']}", 409)
    if _is_stale(state, prop):
        prop["status"] = "stale"
        decide(state, "CORRECTION_ACTION", "human", "n/a", pid, "stale", "Approval refused: the affected records or mapping changed after this proposal was simulated. Create a new proposal.",
               policy_verdict="blocked", reasons=["STALE_APPROVAL"])
        raise SessionError("STALE_APPROVAL", "The records this proposal touches changed after it was verified. Re-create it so it is simulated and verified again.", 409)
    ver = prop["verification"]
    if ver["deterministic"]["verdict"] == "fail":
        raise SessionError("BLOCKED_BY_POLICY", "Deterministic verification failed: " + "; ".join(ver["deterministic"]["reasons"]), 403)
    if ver["final"] == "fail" and not (override_reason or "").strip():
        raise SessionError("OVERRIDE_REASON_REQUIRED", "The independent verifier objected; approving requires a written override reason.", 403)
    try:
        new, before, after = apply_change(state["current"], prop["type"], prop["params"], state["settings"])
    except PolicyError as e:
        raise SessionError(e.code, str(e), e.status)
    cid = nid(state, "C")
    change = {"id": cid, "proposal_id": pid, "type": prop["type"], "actor": "human", "ts": now(), "affected": prop["affected"],
              "before": before, "after": after, "monetary_impact": monetary_impact(state["current"], new),
              "approval": {"by": "human", "note": note, "override_reason": override_reason or None}, "verification": ver,
              "finding_id": prop["finding_id"], "undone": False, "undo_of": None}
    state["current"] = new
    state["changes"].append(change)
    prop["status"] = "applied"
    prop["change_id"] = cid
    if prop["type"] == "ACCEPT_AS_RECORDED":
        state["finding_states"][prop["finding_id"]] = {"status": "accepted", "note": prop["params"].get("note"), "change_id": cid}
    decide(state, "CORRECTION_ACTION", "human", "n/a", pid, "applied", f"{prop['label']} applied as {cid}" + (f"; note: {note}" if note else "") + (f"; verifier override: {override_reason}" if override_reason else ""),
           evidence=prop["affected"], policy_verdict=prop["policy"]["verdict"], reasons=["HUMAN_APPROVED"] + (["VERIFIER_OVERRIDDEN"] if override_reason else []))
    audit(state, "human", "approve", f"{pid} -> {cid} ({prop['type']}; impact {change['monetary_impact']})")
    inspect(state)
    return cid


def _apply_system(state, ctype, params, finding, confidence):
    pol = evaluate(ctype, "system", confidence)
    if pol["verdict"] != "allowed":
        raise PolicyError("NOT_ALLOWED", "; ".join(pol["reasons"]))
    new, before, after = apply_change(state["current"], ctype, params, state["settings"])
    impact = monetary_impact(state["current"], new)
    det = deterministic_verify(ctype, params, before, after, impact, [], None)
    if det["verdict"] != "pass":
        raise PolicyError("VERIFICATION_FAILED", "; ".join(det["reasons"]))
    cid = nid(state, "C")
    state["current"] = new
    state["changes"].append({"id": cid, "proposal_id": None, "type": ctype, "actor": "system", "ts": now(), "affected": list(after), "before": before, "after": after,
                             "monetary_impact": impact, "approval": {"by": "policy:auto", "note": pol["reasons"][0]},
                             "verification": {"deterministic": det, "agent": None, "final": "pass"}, "finding_id": finding["id"], "undone": False, "undo_of": None})
    decide(state, "CORRECTION_ACTION", "system", "deterministic", finding["id"], "auto_applied",
           f"{CHANGE_TYPES[ctype]['label']}: {finding['message'][:160]} (change {cid}, undoable)", confidence=confidence, evidence=list(after),
           policy_verdict="allowed", reasons=pol["reasons"])
    audit(state, "system", "auto_fix", f"{cid} {ctype} on {list(after)}")


def reject(state, pid, note=""):
    prop = state["proposals"].get(pid)
    if not prop or prop["status"] not in ("proposed", "blocked", "stale"):
        raise SessionError("NOT_PENDING", "proposal not pending", 409)
    prop["status"] = "rejected"
    prop["reject_note"] = note
    decide(state, "CORRECTION_ACTION", "human", "n/a", pid, "rejected", f"{prop['label']} rejected" + (f": {note}" if note else ""), policy_verdict="n/a", reasons=["HUMAN_REJECTED"])
    audit(state, "human", "reject", pid)


def defer(state, finding_id, note, requested=False):
    if not any(f["id"] == finding_id for f in state["findings"]):
        raise SessionError("NOT_FOUND", "finding not found", 404)
    state["finding_states"][finding_id] = {"status": "deferred", "note": note, "evidence_requested": requested}
    decide(state, "HUMAN_ESCALATION", "human", "n/a", finding_id, "evidence_requested" if requested else "deferred", note[:300], policy_verdict="n/a",
           reasons=["DEFERRED_REMAINS_IN_EXCEPTION_REPORT"])
    audit(state, "human", "defer", f"{finding_id}: {note[:120]}")


def undo(state, change_id):
    ch = next((c for c in state["changes"] if c["id"] == change_id), None)
    if not ch or ch.get("undone") or ch["type"] == "UNDO":
        raise SessionError("NOT_FOUND", "change not found or already undone", 404)
    try:
        new = undo_snapshot(state["current"], ch)
    except PolicyError as e:
        raise SessionError(e.code, str(e), e.status)
    impact = monetary_impact(state["current"], new)
    state["current"] = new
    ch["undone"] = True
    cid = nid(state, "C")
    state["changes"].append({"id": cid, "proposal_id": None, "type": "UNDO", "actor": "human", "ts": now(), "affected": ch["affected"], "before": ch["after"], "after": ch["before"],
                             "monetary_impact": impact, "approval": {"by": "human", "note": f"undo of {change_id}"}, "verification": None, "undone": False, "undo_of": change_id})
    if ch["type"] == "ACCEPT_AS_RECORDED":
        state["finding_states"].pop(ch["finding_id"], None)
    if ch.get("proposal_id") and ch["proposal_id"] in state["proposals"]:
        state["proposals"][ch["proposal_id"]]["status"] = "undone"
    decide(state, "CORRECTION_ACTION", "human", "n/a", change_id, "undone", f"Change {change_id} ({ch['type']}) reversed exactly by {cid}; rules re-run", policy_verdict="allowed", reasons=["INVERSE_APPLIED"])
    audit(state, "human", "undo", f"{change_id} reversed by {cid}")
    inspect(state)
    return cid


# ------------------------------------------------------------------ settings / destinations

def update_settings(state, s):
    cur = state["settings"]
    import re
    for k in ("period_start", "period_end", "currency", "entity"):
        if k not in s:
            continue
        v = "" if s[k] is None else str(s[k]).strip()
        if k == "currency":
            if v:
                if not re.fullmatch(r"[A-Za-z]{3}", v):
                    raise SessionError("BAD_CURRENCY", "currency must be a 3-letter ISO code", 422)
                old = cur.get(k)
                cur[k] = v.upper()
                if old != cur[k] and not state.get("current"):
                    # Before commit, sheets that inherited the entity currency follow the new setting.
                    for rec in state["recipes"].values():
                        if rec.get("currency") in (None, "", old):
                            rec["currency"] = cur[k]
        elif k == "entity":
            cur[k] = v[:80]
        else:
            if v and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
                raise SessionError("BAD_PERIOD", f"{k} must be YYYY-MM-DD", 422)
            cur[k] = v or None
    if "ai_consent" in s:
        cur["ai_consent"] = bool(s["ai_consent"])
        audit(state, "human", "ai_consent", f"AI agents {'allowed' if cur['ai_consent'] else 'disabled'} for redacted samples")
    if cur.get("period_start") and cur.get("period_end") and cur["period_start"] > cur["period_end"]:
        raise SessionError("BAD_PERIOD", "period start is after period end", 422)
    audit(state, "human", "settings", json.dumps({k: cur[k] for k in ("period_start", "period_end", "currency", "entity")}))
    inspect(state)


def update_qbo(state, date_format=None, overrides=None):
    from .destinations.qbo_ca import TYPE_OPTIONS
    if date_format:
        if date_format not in ("DD/MM/YYYY", "MM/DD/YYYY", "YYYY-MM-DD"):
            raise SessionError("BAD_FORMAT", "unsupported date format", 422)
        state["qbo"]["date_format"] = date_format
    valid = {(t["type"], d) for t in TYPE_OPTIONS for d in t["details"]}
    for aid, v in (overrides or {}).items():
        if not v:
            state["qbo"]["overrides"].pop(aid, None)
            continue
        if (v.get("type"), v.get("detail")) not in valid:
            raise SessionError("BAD_TYPE", f"{v.get('type')}/{v.get('detail')} is not in the profile's type list", 422)
        state["qbo"]["overrides"][aid] = {"type": v["type"], "detail": v["detail"]}
        decide(state, "CORRECTION_ACTION", "human", "n/a", f"qbo:{aid}", "destination_type_set", f"Account {aid} -> QuickBooks {v['type']} / {v['detail']}", policy_verdict="allowed", reasons=["DESTINATION_ONLY_NO_LEDGER_CHANGE"])
    inspect(state)


def set_custom_template(state, name, data=None, filename=None, columns=None):
    from .destinations import custom as C
    if data is not None:
        try:
            t = C.parse_template(filename or "template.csv", data)
        except Exception as e:
            raise SessionError("BAD_TEMPLATE", f"could not read template: {e}", 422)
    elif columns:
        t = C.parse_columns([str(c)[:80] for c in columns][:60], name=name or "custom")
    else:
        raise SessionError("BAD_TEMPLATE", "upload a template or list columns", 422)
    t["name"] = (name or t.get("name") or "custom")[:60]
    t["recipe"] = C.propose_recipe(t["columns"], t["template_hash"], t["name"])
    state["custom"] = t
    audit(state, "human", "custom_template", f"{t['name']}: {len(t['columns'])} columns, hash {t['template_hash'][:12]}")


def custom_recipe_from_ui(recipe, template):
    """The UI edits columns as {name: {op, args, required, confirmed}}; the engine stores an ordered list."""
    if not isinstance(recipe, dict):
        raise SessionError("BAD_RECIPE", "recipe must be an object", 422)
    cols = recipe.get("columns")
    if isinstance(cols, dict):
        names = [c["name"] for c in template["columns"]]
        extra = [k for k in cols if k not in names]
        if extra:
            raise SessionError("BAD_RECIPE", f"columns not in the template: {extra[:5]}", 422)
        out = []
        for c in template["columns"]:
            r = cols.get(c["name"]) or {"op": "blank", "args": {}}
            if not isinstance(r, dict):
                raise SessionError("BAD_RECIPE", f"column {c['name']!r} must be an object", 422)
            op, args = r.get("op", "blank"), dict(r.get("args") or {})
            if op == "date" and not args.get("field"):
                args["field"] = "date"
            if op == "amount":
                args.setdefault("sign", "as_is")
            col = {"name": c["name"], "op": op, "args": args, "required": bool(r.get("required", c.get("required")))}
            if r.get("confirmed") is not None:
                col["confirmed"] = bool(r["confirmed"])
            out.append(col)
        cols = out
    return {"version": 1, "name": template["name"], "template_hash": template["template_hash"], "target_record": "journal_line", "columns": cols}


def custom_recipe_to_ui(recipe):
    if not recipe:
        return None
    return {**{k: v for k, v in recipe.items() if k != "columns"},
            "columns": {c["name"]: {k: c[k] for k in ("op", "args", "required", "confirmed", "confidence") if k in c} for c in recipe.get("columns", [])}}


def set_custom_recipe(state, recipe):
    from .destinations import custom as C
    if not state.get("custom"):
        raise SessionError("NO_TEMPLATE", "add a template first", 409)
    recipe = custom_recipe_from_ui(recipe, state["custom"])
    errs = C.validate_recipe(recipe, state["custom"])
    if errs:
        raise SessionError("BAD_RECIPE", "; ".join(errs[:5]), 422)
    for col in recipe.get("columns", []):
        for c in state["custom"]["columns"]:
            if c["name"] == col["name"]:
                c["required"] = bool(col.get("required", c.get("required")))
    state["custom"]["recipe"] = recipe
    decide(state, "CORRECTION_ACTION", "human", "n/a", "custom_recipe", "recipe_approved", f"Custom destination recipe for {state['custom']['name']} approved ({len(recipe.get('columns', []))} columns)", policy_verdict="allowed", reasons=["DECLARATIVE_RECIPE_ONLY"])
    if state.get("current"):
        res = C.apply_recipe(state["current"], recipe, _withheld(state), state["custom"])
        return {"preview": res.get("preview", []), "errors": res.get("errors", []), "warnings": res.get("warnings", [])}
    return {"preview": [], "errors": [], "warnings": ["commit mapping to preview with data"]}


def _withheld(state):
    out = {}
    for ln in (state.get("current") or {}).get("lines", {}).values():
        if ln["status"] == "quarantined":
            out[ln["journal_id"]] = ln["status_reason"]
    return out


# ------------------------------------------------------------------ export

def readiness(state, q=None):
    out = {}
    if not state.get("current"):
        na = {"status": "unavailable", "blockers": ["commit mapping first"], "warnings": [], "label": ""}
        return {"qbo": dict(na), "generic": dict(na), "custom": dict(na)}
    blockers = [f"{f['rule_id']} {f['title']}: {f['message'][:120]}" for f in blocking_open(state)]
    from .destinations import build_qbo, custom as C
    from .destinations.qbo_ca import LABEL as QL
    q = q or build_qbo(state["current"], state["qbo"]["overrides"], state["qbo"]["date_format"], _withheld(state))
    qb = blockers + [b for b in q["blockers"] if b not in blockers]
    out["qbo"] = {"status": "ready" if not qb else "draft_only", "blockers": qb, "warnings": q["warnings"], "label": QL}
    out["generic"] = {"status": "ready", "blockers": [], "warnings": ([f"{len(blockers)} blocking exception(s) are included in reports/exceptions.csv"] if blockers else []),
                      "label": "Generic canonical data — clearly scoped, with exception report"}
    if state.get("custom"):
        r = C.apply_recipe(state["current"], state["custom"]["recipe"], _withheld(state), state["custom"])
        cb = blockers + r.get("errors", [])
        out["custom"] = {"status": "ready" if not cb else "draft_only", "blockers": cb, "warnings": r.get("warnings", []), "label": C.LABEL}
    else:
        out["custom"] = {"status": "unavailable", "blockers": ["add a destination template"], "warnings": [], "label": "template-validated, importer compatibility unverified"}
    return out


def _report_files(state, target):
    from .destinations import write_csv
    findings = [{**f, "status": finding_status(state, f)} for f in state["findings"]]
    exc_rows = [[f["id"], f["rule_id"], f["severity"], "yes" if f["blocking"] else "no", f["status"], f["title"], f["message"],
                 fmt_cents(f["amount_cents"]) if f.get("amount_cents") is not None else "", ";".join(f["affected"][:20])] for f in findings]
    files = [{"path": "reports/exceptions.csv", "kind": "report", "content": write_csv(exc_rows, ["finding_id", "rule", "severity", "blocking", "status", "title", "message", "amount", "affected_records"], report=True)},
             {"path": "reports/change_log.json", "kind": "report", "content": json.dumps(state["changes"], indent=1, default=str)},
             {"path": "reports/decisions.json", "kind": "report", "content": json.dumps(state["decisions"], indent=1, default=str)},
             {"path": "reports/audit_log.json", "kind": "report", "content": json.dumps(state["audit"], indent=1, default=str)},
             {"path": "reports/mapping_recipes.json", "kind": "report", "content": json.dumps({"version": 1, "recipes": state["recipes"],
                                                                                                "source_files": [{"name": f["name"], "sha256": f["sha256"]} for f in state["files"]]}, indent=1)},
             {"path": "reports/reconciliation.json", "kind": "report", "content": json.dumps(reconcile(state), indent=1, default=str)}]
    wh = _withheld(state)
    if wh:
        rows = [[ln["journal_id"], ln["rid"], ln["account_id"], fmt_cents(ln["debit"]), fmt_cents(ln["credit"]), ln["status_reason"]]
                for ln in state["current"]["lines"].values() if ln["status"] == "quarantined"]
        files.append({"path": "reports/withheld_scope.csv", "kind": "report", "content": write_csv(rows, ["journal_id", "record", "account", "debit", "credit", "reason"], report=True)})
    return files


def export(state, target, mode):
    if target not in ("qbo", "generic", "custom"):
        raise SessionError("BAD_TARGET", "unknown target", 422)
    if mode not in ("ready", "draft"):
        raise SessionError("BAD_MODE", "mode must be ready or draft", 422)
    rd = readiness(state)[target]
    if rd["status"] == "unavailable":
        raise SessionError("EXPORT_UNAVAILABLE", "; ".join(rd["blockers"]), 409)
    if mode == "ready" and rd["status"] != "ready":
        decide(state, "EXPORT_ELIGIBILITY", "system", "deterministic", target, "ready_refused", f"Ready export refused: {len(rd['blockers'])} blocker(s). A clearly marked draft is available.",
               policy_verdict="blocked", reasons=["BLOCKERS_REMAIN"] + [b.split(':')[0] for b in rd["blockers"][:5]])
        raise SessionError("EXPORT_BLOCKED", "Ready export blocked: " + " | ".join(rd["blockers"][:6]), 403, {"blockers": rd["blockers"]})
    from .destinations import build_generic, build_manifest, build_qbo, build_zip, custom as C, expected_from_snapshot, reparse_and_compare
    wh = _withheld(state)
    reparse = None
    if target == "qbo":
        res = build_qbo(state["current"], state["qbo"]["overrides"], state["qbo"]["date_format"], wh)
        exp = expected_from_snapshot(state["current"], res["scope"]["included_journal_ids"])
        reparse = reparse_and_compare(res["files"], exp)
        scope = res["scope"]
    elif target == "generic":
        res = build_generic(state["current"])
        scope = {"withheld_journals": wh, "note": "generic export includes all active records; withheld journals listed in reports"}
    else:
        res = C.apply_recipe(state["current"], state["custom"]["recipe"], wh, state["custom"])
        if not res["files"]:
            raise SessionError("BAD_RECIPE", "; ".join(res.get("errors", [])[:5]), 422)
        scope = {"withheld_journals": wh}
    if reparse:
        state["last_reparse"] = {"target": target, **reparse}
        if reparse["status"] != "passed" and mode == "ready":
            raise SessionError("EXPORT_SELF_CHECK_FAILED", f"Independent re-parse of the generated file did not match: {reparse['detail']}", 500)
    files = list(res["files"]) + _report_files(state, target)
    prefix = "DRAFT_" if mode == "draft" else ""
    manifest = {"product": "LedgerLint", "manifest_status": "DRAFT — not import-ready" if mode == "draft" else "READY (validated scope)",
                "target": target, "label": rd["label"], "created": now(), "session_id": state["session_id"], "data_version": data_version(state),
                "source_files": [{"name": f["name"], "sha256": f["sha256"]} for f in state["files"]], "scope": scope,
                "blockers": rd["blockers"], "warnings": rd["warnings"], "reparse_check": reparse,
                "external_importer_status": "not tested", "advice": "Import lists before transactions. Use a test company or backup before importing."}
    if mode == "draft":
        for f in files:
            if f["path"].startswith("import/"):
                f["path"] = "import/" + prefix + f["path"][len("import/"):]
    data = build_zip(files, manifest)
    full = build_manifest(files, manifest)
    eid = nid(state, "E")
    fname = f"{prefix}ledgerlint_{target}_{state['session_id'][:6]}.zip"
    state["exports"].append({"id": eid, "target": target, "mode": mode, "ts": now(), "filename": fname, "files": [f["path"] for f in files]})
    for rid, locs in (res.get("lineage") or {}).items():
        state["export_lineage"].setdefault(rid, [])
        state["export_lineage"][rid] = [x for x in state["export_lineage"][rid] if x.get("target") != target] + [{**loc, "target": target, "export_id": eid} for loc in locs]
    decide(state, "EXPORT_ELIGIBILITY", "system", "deterministic", target, f"exported_{mode}", f"{target} {mode} export {eid}: {len(files)} files" + (f"; re-parse {reparse['status']}" if reparse else "")
           + (f"; {len(rd['blockers'])} blocker(s) disclosed" if rd["blockers"] else ""), policy_verdict="allowed", reasons=[rd["status"].upper(), "IMPORTER_NOT_TESTED"])
    audit(state, "human", "export", f"{eid} {target}/{mode} -> {fname}")
    state["stage"] = "exported"
    return {"filename": fname, "zip_b64": base64.b64encode(data).decode(), "manifest": full}


# ------------------------------------------------------------------ lineage

def lineage(state, rid):
    stages = []
    rec0 = None
    for st in ("accounts", "lines", "tb", "bank", "parties", "bills"):
        for snapname in ("current", "baseline"):
            s = state.get(snapname) or {}
            if rid in s.get(st, {}):
                rec0 = rec0 or s[st][rid]
    if not rec0:
        raise SessionError("NOT_FOUND", "record not found", 404)
    amt = (rec0.get("debit") or 0) - (rec0.get("credit") or 0) if "debit" in rec0 else rec0.get("amount", rec0.get("closing", rec0.get("total")))
    for src in rec0.get("src", []):
        try:
            f, sh = _sheet(state, src["sheet_id"])
        except SessionError:
            continue
        row = sh["rows"][src["row"]]
        stages.append({"stage": "source", "title": f"{f['name']} / {sh['name']} row {src['row'] + 1}",
                       "detail": {"file_sha256": f["sha256"][:16], **{h or f"col{i + 1}": row[i] if i < len(row) else "" for i, h in enumerate(sh["headers"])}}})
        r = state["recipes"].get(src["sheet_id"]) or {}
        stages.append({"stage": "mapping", "title": f"Mapping recipe ({r.get('source', '?')}, {'confirmed' if r.get('confirmed') else 'unconfirmed'})",
                       "detail": {"record_type": r.get("record_type"), "date_format": r.get("date_format"), "sign_convention": r.get("sign_convention"),
                                  **{f"{k} →": v for k, v in (r.get("field_map") or {}).items()}}})
    base = None
    for st in ("accounts", "lines", "tb", "bank", "parties", "bills"):
        if state.get("baseline") and rid in state["baseline"].get(st, {}):
            base = state["baseline"][st][rid]
    if base:
        stages.append({"stage": "normalized", "title": "Normalized canonical record (baseline)", "detail": _slim(base), "amount_cents": amt, "account_id": base.get("account_id")})
    for c in state["changes"]:
        if rid in c.get("after", {}) or rid in c.get("before", {}) or rid in c.get("affected", []):
            a = c.get("after", {}).get(rid) or {}
            stages.append({"stage": "change", "title": f"{c['id']} {c['type']}{' (undone)' if c.get('undone') else ''}",
                           "detail": {"actor": c["actor"], "approval": (c.get("approval") or {}).get("by"), "note": (c.get("approval") or {}).get("note"),
                                      "verification": (c.get("verification") or {}).get("final"), "status_after": a.get("status"), "account_after": a.get("account_id"),
                                      "monetary_impact": json.dumps(c.get("monetary_impact"))},
                           "account_id": a.get("account_id")})
    cur = None
    for st in ("accounts", "lines", "tb", "bank", "parties", "bills"):
        if state.get("current") and rid in state["current"].get(st, {}):
            cur = state["current"][st][rid]
    if cur:
        stages.append({"stage": "normalized", "title": f"Current record (status: {cur['status']})", "detail": _slim(cur), "amount_cents": amt, "account_id": cur.get("account_id")})
    for loc in state["export_lineage"].get(rid, []):
        stages.append({"stage": "export", "title": f"Exported to {loc['file']} row {loc['row']}", "detail": loc, "amount_cents": amt, "account_id": (cur or {}).get("account_id")})
    if cur and cur["status"] != "active":
        stages.append({"stage": "export", "title": f"Not exported as importer data: {cur['status']}", "detail": {"reason": cur.get("status_reason")}})
    return {"rid": rid, "stages": stages}


def _slim(r):
    out = {}
    for k, v in r.items():
        if k == "src":
            continue
        if k in ("debit", "credit", "amount", "closing", "opening", "total") and isinstance(v, int):
            v = fmt_cents(v)
        if k == "issues":
            v = "; ".join(f"{i['field']}:{i['code']}" for i in v)
        out[k] = v
    return out


# ------------------------------------------------------------------ view

def conservation(state):
    by = Counter()
    data_rows = canonical = ignored = quarantined = 0
    cur = state.get("current") or {}
    rids = set()
    for st in ("accounts", "lines", "tb", "bank", "parties", "bills"):
        rids |= set((state.get("baseline") or {}).get(st, {}))
    for f in state["files"]:
        for sh in f["sheets"]:
            r = state["recipes"].get(sh["sheet_id"]) or {}
            for i, c in enumerate(sh["row_classes"]):
                by[c["cls"]] += 1
                if c["cls"] == "data":
                    data_rows += 1
                    if r.get("record_type") == "ignore":
                        ignored += 1
                    elif f"{sh['sheet_id']}:r{i}" in rids:
                        canonical += 1
    for st in ("lines", "accounts", "tb", "bank", "parties", "bills"):
        quarantined += sum(1 for x in cur.get(st, {}).values() if x["status"] != "active")
    src = sum(by.values())
    out = {"source_rows": src, "by_class": dict(by), "data_rows": data_rows, "canonical": canonical, "ignored_sheet_rows": ignored,
           "quarantined_rows": quarantined, "unaccounted": (data_rows - canonical - ignored) if state.get("baseline") else 0}
    state["_conservation"] = out
    return out


def view(state) -> dict:
    ai = ai_status()
    findings = [{**f, "status": finding_status(state, f)} for f in state["findings"]]
    findings += [dict(v) for v in state["resolved_log"].values()]
    for p in state["proposals"].values():
        if p["status"] == "proposed" and state.get("current") and _is_stale(state, p):
            p["status"] = "stale"
    cons = conservation(state)
    health = {"checks_executed": len(state["executed"]), "rules_total": len(REGISTRY), "not_applicable": state["not_applicable"],
              "by_status": dict(Counter(f["status"] for f in findings)), "by_severity": dict(Counter(f["severity"] for f in findings if f["status"] not in ("resolved", "auto_fixed"))),
              "by_group": dict(Counter(f["group"] for f in findings if f["status"] not in ("resolved", "auto_fixed")))}
    files = []
    for f in state["files"]:
        sheets = []
        for sh in f["sheets"]:
            data_idx = M.data_row_indices(sh)
            sheets.append({"sheet_id": sh["sheet_id"], "name": sh["name"], "header_row": sh["header_row"], "headers": sh["headers"], "n_rows": len(sh["rows"]),
                           "row_classes": dict(Counter(c["cls"] for c in sh["row_classes"])), "sample": [sh["rows"][i] for i in data_idx[:8]],
                           "notes": sh["notes"][:20], "duplicate_headers": sh["duplicate_headers"], "recipe": state["recipes"].get(sh["sheet_id"]),
                           "proposal": state["mapping_proposals"].get(sh["sheet_id"]), "validation": state["validations"].get(sh["sheet_id"])})
        files.append({"file_id": f["file_id"], "name": f["name"], "sha256": f["sha256"], "kind": f["kind"], "size": f["size"], "sheets": sheets})
    qbo_view = {"date_format": state["qbo"]["date_format"], "accounts": [], "type_options": []}
    q = None
    try:
        from .destinations.qbo_ca import TYPE_OPTIONS, build_qbo
        qbo_view["type_options"] = TYPE_OPTIONS
        if state.get("current"):
            q = build_qbo(state["current"], state["qbo"]["overrides"], state["qbo"]["date_format"], _withheld(state))
            qbo_view["accounts"] = [{"account_id": a["account_id"], "name": a["name"], "full_name": a.get("full_name"), "type": a.get("type"), "detail": a.get("detail"),
                                     "provenance": a.get("provenance")} for a in q["account_rows"]]
    except Exception as e:  # destination preview must never break the workbench
        qbo_view["error"] = str(e)[:200]
    rec = reconcile(state) if state.get("current") else None
    return {
        "session_id": state["session_id"], "stage": state["stage"], "demo": state["demo"], "created": state["created"],
        "ai": {"mode": "live" if ai_on(state) else "deterministic", "available": ai["available"], "consent": bool(state["settings"].get("ai_consent")),
               "models": ai["models"], "note": ("Live AI agents receive only redacted headers, value shapes and bounded evidence; they cannot change records."
                                                if ai["available"] else "No AI provider key configured: mapping, investigation and verification run as deterministic playbooks. AI investigation unavailable.")},
        "settings": {k: state["settings"].get(k) for k in ("period_start", "period_end", "currency", "entity")},
        "files": files, "conservation": cons if state.get("baseline") else None, "health": health if state.get("baseline") else None, "findings": findings,
        "investigations": state["investigations"], "proposals": list(state["proposals"].values()),
        "changes": [{k: v for k, v in c.items()} for c in state["changes"]], "decisions": state["decisions"][-300:], "audit": state["audit"][-300:],
        "reconciliation": rec, "export_readiness": readiness(state, q), "qbo": qbo_view,
        "custom": ({**{k: state["custom"].get(k) for k in ("name", "columns", "template_hash", "notes")}, "recipe": custom_recipe_to_ui(state["custom"].get("recipe"))}
                   if state.get("custom") else None),
        "rules": catalog(), "exports": state["exports"], "categories": CATEGORIES,
        "accounts": sorted([{"account_id": a["account_id"].strip(), "name": a["name"]} for a in (state.get("current") or {}).get("accounts", {}).values() if a["status"] == "active"], key=lambda a: a["account_id"]),
    }


# ------------------------------------------------------------------ demo loader

def load_demo(state, fixtures_dir):
    import os
    names = sorted(n for n in os.listdir(fixtures_dir) if n.endswith((".csv", ".xlsx")))
    uploads = [(n, open(os.path.join(fixtures_dir, n), "rb").read()) for n in names]
    add_files(state, uploads)
    audit(state, "system", "demo", "synthetic demo fixtures loaded (fictional company; no real data)")
