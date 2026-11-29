"""Permission gate, typed change execution, simulation and undo.

Only this module writes canonical records. Agents can only *propose*; the
permission gate decides, deterministic verification must pass, and every
applied change stores its exact inverse.
"""
from __future__ import annotations

import copy
from collections import defaultdict
from datetime import date

from .schema import CATEGORIES
from .util import short_hash


class PolicyError(Exception):
    def __init__(self, code: str, message: str, status: int = 403):
        super().__init__(message)
        self.code = code
        self.status = status


# risk: low|medium|high|forbidden ; monetary: changes amount/classification/scope of money
CHANGE_TYPES = {
    "TRIM_ID_WHITESPACE": {"risk": "low", "monetary": False, "auto": True, "label": "Trim identifier whitespace",
                           "why": "Allowlisted formatting fix; collision-checked; no amount or account meaning changes"},
    "EXCLUDE_DUPLICATE_REPRESENTATION": {"risk": "medium", "monetary": True, "auto": False, "label": "Exclude duplicate export representation",
                                         "why": "Identity-proven duplicate of the same source line; both source references preserved; requires approval because totals change"},
    "ADD_ACCOUNT_FROM_EVIDENCE": {"risk": "medium", "monetary": False, "auto": False, "label": "Add missing account from trial-balance evidence",
                                  "why": "Name taken from independent TB evidence; category confirmed by a human"},
    "SET_JOURNAL_DATE": {"risk": "medium", "monetary": False, "auto": False, "human_only": True, "label": "Set journal date (human-supplied)",
                         "why": "Dates are never guessed; a person supplies the value, evidence may suggest it"},
    "RECLASSIFY_LINE_ACCOUNT": {"risk": "high", "monetary": True, "auto": False, "human_only": True, "label": "Reclassify a line to another account",
                                "why": "Changes financial classification; explicit accountant authorization required"},
    "QUARANTINE_JOURNAL": {"risk": "medium", "monetary": True, "auto": False, "label": "Withhold whole journal from export",
                           "why": "Removes a whole journal from export scope (never a subset of lines); reported as withheld scope"},
    "SET_ACCOUNT_CATEGORY": {"risk": "medium", "monetary": False, "auto": False, "human_only": True, "label": "Set account category",
                             "why": "Classification of an account; human decision"},
    "ACCEPT_AS_RECORDED": {"risk": "low", "monetary": False, "auto": False, "human_only": True, "label": "Accept as recorded (human attestation)",
                           "why": "No data change; the accountant attests the records are correct, with a note"},
    # forbidden — exist so attempts are evaluated and logged, never executed
    "CHANGE_AMOUNT": {"risk": "forbidden", "monetary": True, "forbidden": True, "label": "Edit a monetary amount",
                      "why": "LedgerLint never edits amounts; correct them in the source system and re-import"},
    "ADD_BALANCING_LINE": {"risk": "forbidden", "monetary": True, "forbidden": True, "label": "Add a balancing line",
                           "why": "Fabricating entries to make totals match is forbidden, even with approval"},
    "DELETE_RECORD": {"risk": "forbidden", "monetary": True, "forbidden": True, "label": "Delete a record",
                      "why": "Source records are never deleted; only identity-proven duplicate representations can be excluded"},
}


def evaluate(ctype: str, actor: str, confidence: float | None = None) -> dict:
    """Server-side permission decision. Never depends on the frontend."""
    spec = CHANGE_TYPES.get(ctype)
    if not spec:
        return {"verdict": "blocked", "reasons": ["UNKNOWN_CHANGE_TYPE"]}
    if spec.get("forbidden"):
        return {"verdict": "blocked", "reasons": ["BLOCKED_BY_INVARIANT", spec["why"]]}
    if actor.startswith("agent"):
        return {"verdict": "blocked", "reasons": ["AGENTS_CANNOT_WRITE", "Agents may only propose; a person or the auto-safe policy applies changes"]}
    if actor == "system":
        if spec.get("auto") and (confidence or 0) >= 0.95:
            return {"verdict": "allowed", "reasons": ["ALLOWLISTED_SAFE_ACTION", f"confidence {confidence:.2f} >= 0.95"]}
        return {"verdict": "blocked", "reasons": ["NOT_ALLOWLISTED_FOR_AUTO", "requires human approval"]}
    if actor == "human":
        return {"verdict": "requires_approval" if spec["monetary"] or spec["risk"] != "low" else "allowed",
                "reasons": ["HUMAN_AUTHORIZED", spec["why"]]}
    return {"verdict": "blocked", "reasons": ["UNKNOWN_ACTOR"]}


# ------------------------------------------------------------------ helpers

STORES = ("accounts", "lines", "tb", "bank", "parties", "bills")


def find_store(snap, rid):
    for s in STORES:
        if rid in snap.get(s, {}):
            return s
    return None


def records_hash(snap, rids) -> str:
    return short_hash({rid: snap.get(find_store(snap, rid) or "lines", {}).get(rid) for rid in sorted(rids)}, 16)


def _line_sig(ln):
    return (ln["journal_id"], ln.get("line_id"), ln.get("date"), ln["account_id"].strip(), ln["debit"], ln["credit"],
            (ln.get("description") or "").strip(), ln.get("party", ""))


def monetary_impact(before_snap, after_snap) -> list[dict]:
    def tot(s):
        t = defaultdict(lambda: [0, 0])
        for ln in s["lines"].values():
            if ln["status"] == "active":
                t[ln["account_id"].strip()][0] += ln["debit"]
                t[ln["account_id"].strip()][1] += ln["credit"]
        return t
    b, a = tot(before_snap), tot(after_snap)
    out = []
    for acc in sorted(set(b) | set(a)):
        dd, cd = a[acc][0] - b[acc][0], a[acc][1] - b[acc][1]
        if dd or cd:
            out.append({"account_id": acc, "debit_delta": dd, "credit_delta": cd})
    return out


def affected_rids(snap, ctype, params) -> list[str]:
    if ctype == "TRIM_ID_WHITESPACE":
        return list(params["rids"])
    if ctype == "EXCLUDE_DUPLICATE_REPRESENTATION":
        return [params["keep_rid"], *params["exclude_rids"]]
    if ctype in ("QUARANTINE_JOURNAL", "SET_JOURNAL_DATE"):
        return sorted(r for r, ln in snap["lines"].items() if ln["journal_id"] == params["journal_id"] and ln["status"] != "excluded")
    if ctype == "RECLASSIFY_LINE_ACCOUNT":
        return [params["rid"]]
    if ctype == "ADD_ACCOUNT_FROM_EVIDENCE":
        return [f"derived:acct:{params['account_id']}", params["tb_rid"]]
    if ctype == "SET_ACCOUNT_CATEGORY":
        return [params["rid"]]
    return []


def clone_snapshot(snap: dict) -> dict:
    """Copy-on-write clone: every record dict is copied; nested lists are only ever replaced, never mutated."""
    return {st: ({rid: dict(r) for rid, r in recs.items()} if isinstance(recs, dict) else copy.deepcopy(recs)) for st, recs in snap.items()}


def apply_change(snap: dict, ctype: str, params: dict, settings: dict | None = None) -> tuple[dict, dict, dict]:
    """Pure: returns (new_snapshot, before, after). Raises PolicyError on failed preconditions."""
    spec = CHANGE_TYPES.get(ctype)
    if not spec or spec.get("forbidden"):
        raise PolicyError("BLOCKED_BY_INVARIANT", (spec or {}).get("why", "unknown change type"))
    new = clone_snapshot(snap)
    before, after = {}, {}

    def touch(store, rid):
        before[rid] = copy.deepcopy(snap[store].get(rid))
        return new[store][rid]

    acct_ids = {a["account_id"] for a in snap["accounts"].values() if a["status"] == "active"}

    if ctype == "TRIM_ID_WHITESPACE":
        fld = params["field"]
        for rid in params["rids"]:
            st = find_store(snap, rid)
            if not st:
                raise PolicyError("PRECONDITION_FAILED", f"record {rid} not found", 409)
            raw = snap[st][rid].get(fld)
            if not isinstance(raw, str) or raw == raw.strip():
                raise PolicyError("PRECONDITION_FAILED", f"{rid}.{fld} has no surrounding whitespace", 409)
            t = raw.strip()
            if st in ("lines", "tb") and fld == "account_id" and t not in acct_ids:
                raise PolicyError("COLLISION_CHECK_FAILED", f"trimmed account {t!r} does not exist in the chart of accounts; not a harmless alias", 409)
            if st == "accounts" and fld == "account_id" and t in acct_ids:
                raise PolicyError("COLLISION_CHECK_FAILED", f"trimmed id {t!r} collides with an existing account", 409)
            rec = touch(st, rid)
            rec[fld] = t
            after[rid] = rec
    elif ctype == "EXCLUDE_DUPLICATE_REPRESENTATION":
        keep = snap["lines"].get(params["keep_rid"])
        if not keep:
            raise PolicyError("PRECONDITION_FAILED", "kept record not found", 409)
        for rid in params["exclude_rids"]:
            ln = snap["lines"].get(rid)
            if not ln or ln["status"] != "active":
                raise PolicyError("PRECONDITION_FAILED", f"{rid} not active", 409)
            if _line_sig(ln) != _line_sig(keep) or not ln.get("line_id"):
                raise PolicyError("IDENTITY_NOT_PROVEN", "records differ; only identical representations with the same journal and line id can be excluded", 409)
        k = touch("lines", params["keep_rid"])
        for rid in params["exclude_rids"]:
            r = touch("lines", rid)
            r["status"] = "excluded"
            r["status_reason"] = f"duplicate representation of {params['keep_rid']} (same journal {keep['journal_id']} line {keep['line_id']}, identical content)"
            k["src"] = k["src"] + [s for s in r["src"] if s not in k["src"]]
            after[rid] = r
        after[params["keep_rid"]] = k
    elif ctype == "ADD_ACCOUNT_FROM_EVIDENCE":
        aid = params["account_id"]
        if aid in acct_ids:
            raise PolicyError("PRECONDITION_FAILED", f"account {aid} already exists", 409)
        tb = snap["tb"].get(params["tb_rid"])
        if not tb or tb["account_id"].strip() != aid or not tb.get("account_name"):
            raise PolicyError("EVIDENCE_MISSING", "trial-balance evidence with this account id and a name is required", 409)
        if params.get("category") not in CATEGORIES:
            raise PolicyError("PRECONDITION_FAILED", f"category must be one of {CATEGORIES}", 422)
        rid = f"derived:acct:{aid}"
        before[rid] = None
        rec = {"rid": rid, "account_id": aid, "name": tb["account_name"], "category": params["category"], "category_raw": params["category"],
               "subtype": "", "parent_id": None, "active": True, "status": "active", "derived": True,
               "status_reason": f"added from trial balance evidence {params['tb_rid']} by approved change", "src": list(tb["src"])}
        new["accounts"][rid] = rec
        after[rid] = rec
    elif ctype == "SET_JOURNAL_DATE":
        try:
            d = date.fromisoformat(params["date"])
        except Exception:
            raise PolicyError("PRECONDITION_FAILED", "date must be YYYY-MM-DD", 422)
        if settings and settings.get("period_start") and not (settings["period_start"] <= d.isoformat() <= settings["period_end"]):
            raise PolicyError("PRECONDITION_FAILED", "date is outside the declared period", 422)
        rids = [r for r, ln in snap["lines"].items() if ln["journal_id"] == params["journal_id"] and ln["status"] == "active"]
        if not rids:
            raise PolicyError("PRECONDITION_FAILED", "journal not found", 409)
        for rid in rids:
            r = touch("lines", rid)
            r["date"] = d.isoformat()
            if r.get("issues"):
                r["issues"] = [i for i in r["issues"] if not (i["field"] == "date")]
                if not r["issues"]:
                    r.pop("issues")
            r["date_note"] = f"date supplied by accountant (source value {r.get('date_raw')!r})"
            after[rid] = r
    elif ctype == "RECLASSIFY_LINE_ACCOUNT":
        ln = snap["lines"].get(params["rid"])
        if not ln or ln["status"] != "active":
            raise PolicyError("PRECONDITION_FAILED", "line not active", 409)
        if params["to_account_id"] not in acct_ids:
            raise PolicyError("PRECONDITION_FAILED", "target account does not exist", 409)
        r = touch("lines", params["rid"])
        r["reclassified_from"] = r["account_id"]
        r["account_id"] = params["to_account_id"]
        after[params["rid"]] = r
    elif ctype == "QUARANTINE_JOURNAL":
        rids = [r for r, ln in snap["lines"].items() if ln["journal_id"] == params["journal_id"] and ln["status"] == "active"]
        if not rids:
            raise PolicyError("PRECONDITION_FAILED", "journal has no active lines", 409)
        for rid in rids:
            r = touch("lines", rid)
            r["status"] = "quarantined"
            r["status_reason"] = params.get("reason") or "withheld from export by approved decision"
            after[rid] = r
    elif ctype == "SET_ACCOUNT_CATEGORY":
        a = snap["accounts"].get(params["rid"])
        if not a or params.get("category") not in CATEGORIES:
            raise PolicyError("PRECONDITION_FAILED", "account or category invalid", 422)
        r = touch("accounts", params["rid"])
        r["category"] = params["category"]
        after[params["rid"]] = r
    elif ctype == "ACCEPT_AS_RECORDED":
        if not (params.get("note") or "").strip():
            raise PolicyError("PRECONDITION_FAILED", "an attestation note is required", 422)
    return new, before, after


def undo_snapshot(snap: dict, change: dict) -> dict:
    """Restore the exact before-state if the affected records still equal the change's after-state."""
    new = clone_snapshot(snap)
    for rid, after_rec in change["after"].items():
        st = find_store(snap, rid) or ("accounts" if rid.startswith("derived:acct:") else "lines")
        cur = snap.get(st, {}).get(rid)
        if cur != after_rec:
            raise PolicyError("UNDO_CONFLICT", f"{rid} changed after this change was applied; undo the later change first", 409)
    for rid, before_rec in change["before"].items():
        st = find_store(snap, rid) or ("accounts" if rid.startswith("derived:acct:") else "lines")
        if before_rec is None:
            new[st].pop(rid, None)
        else:
            new[st][rid] = copy.deepcopy(before_rec)
    return new
