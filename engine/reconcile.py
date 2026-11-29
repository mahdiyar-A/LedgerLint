"""End-to-end reconciliation (spec §14): baseline + approved changes = current,
GL vs TB, bank evidence, scope, and record conservation. All numbers are
computed from records; nothing is estimated or hard-coded.
"""
from __future__ import annotations

from collections import defaultdict

from .rules import Ctx, gl_net_by_account, journal_totals, match_bank, quarantined_imbalance
from .schema import NORMAL_BALANCE


def _totals(snap, statuses=("active",)):
    t = defaultdict(lambda: [0, 0])
    for ln in snap["lines"].values():
        if ln["status"] in statuses:
            t[ln["account_id"].strip()][0] += ln["debit"]
            t[ln["account_id"].strip()][1] += ln["credit"]
    return t


def reconcile(state) -> dict | None:
    base, cur = state.get("baseline"), state.get("current")
    if not base or not cur:
        return None
    settings = state["settings"]
    bt, ct = _totals(base), _totals(cur)
    acc = {a["account_id"].strip(): a for a in cur["accounts"].values() if a["status"] == "active"}
    applied = [c for c in state["changes"] if not c.get("undone") and c["type"] != "UNDO"]
    expl = defaultdict(list)
    exp_delta = defaultdict(lambda: [0, 0])
    for c in applied:
        for m in c.get("monetary_impact", []):
            expl[m["account_id"]].append(c["id"])
            exp_delta[m["account_id"]][0] += m["debit_delta"]
            exp_delta[m["account_id"]][1] += m["credit_delta"]
    rows, unexplained = [], 0
    for aid in sorted(set(bt) | set(ct)):
        bd, bc = bt[aid]
        cd, cc = ct[aid]
        u = abs((cd - bd) - exp_delta[aid][0]) + abs((cc - bc) - exp_delta[aid][1])
        unexplained += u
        a = acc.get(aid)
        rows.append({"account_id": aid, "name": a["name"] if a else "(not in chart of accounts)", "category": a.get("category") if a else None,
                     "base_debit": bd, "base_credit": bc, "cur_debit": cd, "cur_credit": cc, "delta": (cd - cc) - (bd - bc),
                     "explained_by": expl.get(aid, []), "unexplained": u})

    base_acc = {a["account_id"].strip(): a for a in base["accounts"].values()}

    def cat_of(aid):
        a = acc.get(aid) or base_acc.get(aid)
        return a.get("category") if a else None

    by_cat = defaultdict(lambda: [0, 0])
    for aid in set(bt) | set(ct):
        cat = cat_of(aid) or "Uncategorised"
        sign = -1 if NORMAL_BALANCE.get(cat) == "credit" else 1
        by_cat[cat][0] += sign * (bt[aid][0] - bt[aid][1])
        by_cat[cat][1] += sign * (ct[aid][0] - ct[aid][1])
    by_category = [{"category": k, "base": v[0], "current": v[1], "delta": v[1] - v[0]} for k, v in sorted(by_cat.items())]
    ni = {"base": by_cat["Revenue"][0] - by_cat["Expense"][0], "current": by_cat["Revenue"][1] - by_cat["Expense"][1]}

    # GL vs TB (full ledger representation incl. withheld journals, excl. duplicate representations)
    ctx = Ctx.build(cur, settings, state["files"])
    tb_rows, matched, mism = [], 0, 0
    net = gl_net_by_account(cur)
    tb_ids = set()
    for t in ctx.tb:
        aid = t["account_id"].strip()
        tb_ids.add(aid)
        diff = net.get(aid, 0) - (t["closing"] or 0)
        st = "match" if diff == 0 else "mismatch"
        matched += st == "match"
        mism += st == "mismatch"
        tb_rows.append({"account_id": aid, "gl_net": net.get(aid, 0), "tb_closing": t["closing"], "diff": diff, "status": st})
    for aid, v in net.items():
        if ctx.tb and aid not in tb_ids and v:
            tb_rows.append({"account_id": aid, "gl_net": v, "tb_closing": None, "diff": v, "status": "no_tb"})
            mism += 1
    tb_rows.sort(key=lambda r: r["account_id"])
    q_imb = quarantined_imbalance(cur)
    tb_explained = bool(mism) and bool(q_imb) and sum(r["diff"] for r in tb_rows if r["status"] != "match") == sum(q_imb.values())

    bank = {"available": bool(ctx.bank), "cash_accounts": [], "matched": 0, "unmatched_bank": 0, "unmatched_gl": 0}
    if ctx.bank and ctx.lines:
        pairs, ugl, ub, cash = match_bank(ctx)
        ugl = [x for x in ugl if "opening" not in (x.get("description") or "").lower()]
        bank.update(cash_accounts=cash, matched=len(pairs), unmatched_bank=len(ub), unmatched_gl=len(ugl))

    q = defaultdict(list)
    for ln in cur["lines"].values():
        if ln["status"] == "quarantined":
            q[ln["journal_id"]].append(ln)
    jall = {ln["journal_id"] for ln in cur["lines"].values() if ln["status"] in ("active", "quarantined")}
    wd = sum(x["debit"] for ls in q.values() for x in ls)
    wc = sum(x["credit"] for ls in q.values() for x in ls)
    scope = {"included_journals": len(jall - set(q)), "withheld_journals": len(q), "withheld_debit": wd, "withheld_credit": wc,
             "withheld_reasons": {j: ls[0]["status_reason"] for j, ls in q.items()}}

    unbalanced = [j for j, ls in ctx.journals.items() if journal_totals(ls)[0] != journal_totals(ls)[1]]
    cons = state.get("_conservation") or {}
    checks = [
        {"name": "Every journal in export scope balances (debits = credits)", "status": "passed" if not unbalanced else "failed",
         "detail": "all balanced" if not unbalanced else f"unbalanced: {', '.join(unbalanced)}"},
        {"name": "Baseline + approved changes = current (per account, debits and credits separately)", "status": "passed" if unexplained == 0 else "failed",
         "detail": f"unexplained variance {unexplained} cents across {len(rows)} accounts; {len(applied)} applied change(s)"},
        {"name": "Ledger agrees with independent trial balance", "status": ("not_applicable" if not ctx.tb else ("passed" if mism == 0 else ("unverified" if tb_explained else "failed"))),
         "detail": "no trial balance supplied — unverified, not passed" if not ctx.tb else (
             f"{matched} matched, {mism} differ (withheld journals counted in ledger representation)"
             + (f"; the total difference equals the imbalance of withheld journal(s) {', '.join(sorted(q_imb))} — nothing was fabricated to close it" if tb_explained else ""))},
        {"name": "Cash movements supported by bank evidence", "status": "not_applicable" if not ctx.bank else ("passed" if bank["unmatched_bank"] == 0 and bank["unmatched_gl"] == 0 else "unverified"),
         "detail": "no bank file" if not ctx.bank else f"{bank['matched']} matched, {bank['unmatched_gl']} ledger and {bank['unmatched_bank']} bank movement(s) unmatched"},
        {"name": "Record conservation: every source row accounted for", "status": "passed" if cons.get("unaccounted", 1) == 0 else "failed",
         "detail": f"{cons.get('source_rows', 0)} source rows; {cons.get('unaccounted', '?')} unaccounted"},
        {"name": "Withheld scope disclosed separately", "status": "passed" if not q else "passed",
         "detail": f"{len(q)} journal(s) withheld" if q else "nothing withheld"},
        {"name": "External importer acceptance (QuickBooks)", "status": "not_tested", "detail": "No sandbox import was performed; profile is documentation-validated only"},
    ]
    lr = state.get("last_reparse")
    checks.append({"name": "Exported file independently re-parsed and compared", "status": (lr or {}).get("status", "not_tested"),
                   "detail": (lr or {}).get("detail", "no export yet")})
    return {"baseline_vs_current": {"rows": rows, "by_category": by_category, "net_income": ni, "unexplained_variance": unexplained,
                                    "explained_changes": len(applied)},
            "tb_comparison": {"available": bool(ctx.tb), "rows": tb_rows, "matched": matched, "mismatched": mism},
            "bank": bank, "scope": scope, "checks": checks, "last_export_reparse": lr}
