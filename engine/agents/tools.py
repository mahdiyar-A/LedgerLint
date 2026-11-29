"""Read-only evidence tools shared by the deterministic playbooks and the LLM
investigator. Tools return redacted, bounded JSON: party names are
pseudonymised, free text is truncated, and at most 12 rows come back.
No tool can write anything.
"""
from __future__ import annotations

import json
from datetime import date

from ..rules import Ctx, gl_net_by_account, journal_totals
from ..util import fmt_cents

MAX_ROWS = 12


class Tools:
    def __init__(self, ctx: Ctx, findings: list[dict]):
        self.ctx = ctx
        self.findings = {f["id"]: f for f in findings}
        self._pseudo: dict[str, str] = {}
        self.calls = 0

    # ---- redaction
    def party(self, name: str) -> str:
        if not name:
            return ""
        key = name.strip().lower()
        if key not in self._pseudo:
            self._pseudo[key] = f"Party-{len(self._pseudo) + 1}"
        return self._pseudo[key]

    @staticmethod
    def text(s: str) -> str:
        s = (s or "").replace("\n", " ")
        return s[:60]

    def _line(self, ln):
        return {"rid": ln["rid"], "journal_id": ln["journal_id"], "line_id": ln.get("line_id"), "date": ln.get("date") or f"INVALID({ln.get('date_raw')})",
                "account_id": ln["account_id"].strip(), "account_name": self._acct_name(ln["account_id"].strip()),
                "debit": fmt_cents(ln["debit"]), "credit": fmt_cents(ln["credit"]), "party": self.party(ln.get("party", "")),
                "description_untrusted": self.text(ln.get("description", ""))}

    def _acct_name(self, aid):
        recs = self.ctx.acct_by_id.get(aid) or [a for a in self.ctx.accounts if a["account_id"].strip() == aid]
        return recs[0]["name"] if recs else None

    # ---- tools (name -> callable(args) -> (dict, evidence))
    def lookup_journal(self, journal_id: str):
        ls = self.ctx.journals.get(journal_id, [])
        d, c = journal_totals(ls)
        return {"journal_id": journal_id, "found": bool(ls), "lines": [self._line(x) for x in ls[:MAX_ROWS]], "debits": fmt_cents(d), "credits": fmt_cents(c),
                "balanced": d == c}, [x["rid"] for x in ls]

    def account_info(self, account_id: str):
        aid = account_id.strip()
        recs = [a for a in self.ctx.accounts if a["account_id"].strip() == aid]
        tb = [t for t in self.ctx.tb if t["account_id"].strip() == aid]
        return {"account_id": aid, "in_chart_of_accounts": bool(recs),
                "coa": [{"name": a["name"], "category": a.get("category"), "parent_id": a.get("parent_id")} for a in recs],
                "trial_balance": [{"rid": t["rid"], "name": t["account_name"], "closing": fmt_cents(t["closing"])} for t in tb],
                "neighbours_same_prefix": sorted({(a["account_id"].strip(), a.get("category")) for a in self.ctx.accounts if a["account_id"].strip()[:1] == aid[:1] and a["account_id"].strip() != aid})[:8]
                }, [a["rid"] for a in recs] + [t["rid"] for t in tb]

    def tb_compare(self, account_id: str):
        aid = account_id.strip()
        net = gl_net_by_account(self.ctx.snap).get(aid, 0)
        tb = [t for t in self.ctx.tb if t["account_id"].strip() == aid]
        clo = tb[0]["closing"] if tb else None
        return {"account_id": aid, "gl_net": fmt_cents(net), "tb_closing": fmt_cents(clo) if clo is not None else None,
                "difference": fmt_cents(net - clo) if clo is not None else None}, [t["rid"] for t in tb]

    def find_bank_movements(self, amount: str, around_date: str | None = None, window_days: int = 7):
        from ..util import parse_amount_cents
        try:
            cents = abs(parse_amount_cents(amount) or 0)
        except Exception:
            return {"error": "amount must be a number like 12500.00"}, []
        out = []
        for b in self.ctx.bank:
            if b.get("amount") is None or abs(b["amount"]) != cents:
                continue
            if around_date and b.get("date"):
                try:
                    gap = abs((date.fromisoformat(b["date"]) - date.fromisoformat(around_date[:10])).days)
                except ValueError:
                    gap = 0
                if gap > max(0, min(int(window_days), 45)):
                    continue
            out.append(b)
        return {"amount": fmt_cents(cents), "matches": [{"rid": b["rid"], "date": b["date"], "amount": fmt_cents(b["amount"]), "reference": b.get("reference"),
                                                         "description_untrusted": self.text(b.get("description", ""))} for b in out[:MAX_ROWS]], "count": len(out)}, [b["rid"] for b in out]

    def find_bills(self, party: str | None = None, amount: str | None = None):
        from ..util import parse_amount_cents
        cents = None
        if amount:
            try:
                cents = abs(parse_amount_cents(amount) or 0)
            except Exception:
                cents = None
        out = []
        for b in self.ctx.bills:
            if cents is not None and b.get("total") != cents:
                continue
            if party and self.party(b.get("party", "")) != party and (b.get("party", "").lower() != party.lower()):
                continue
            out.append(b)
        return {"bills": [{"rid": b["rid"], "doc_id": b["doc_id"], "party": self.party(b["party"]), "date": b.get("date"), "total": fmt_cents(b.get("total")),
                           "status": b.get("status_doc")} for b in out[:MAX_ROWS]], "count": len(out)}, [b["rid"] for b in out]

    def monthly_totals(self, account_id: str):
        aid = account_id.strip()
        by: dict[str, int] = {}
        for ln in self.ctx.lines:
            if ln["account_id"].strip() == aid and ln.get("date"):
                by[ln["date"][:7]] = by.get(ln["date"][:7], 0) + ln["debit"] - ln["credit"]
        return {"account_id": aid, "months": {k: fmt_cents(v) for k, v in sorted(by.items())}}, []

    def related_findings(self, finding_id: str):
        f = self.findings.get(finding_id)
        if not f:
            return {"error": "unknown finding"}, []
        aff = set(f["affected"])
        rel = [{"id": g["id"], "rule_id": g["rule_id"], "title": g["title"], "message": g["message"][:160]}
               for g in self.findings.values() if g["id"] != finding_id and aff & set(g["affected"])]
        return {"finding_id": finding_id, "related": rel[:MAX_ROWS]}, []

    SPECS = [
        {"name": "lookup_journal", "description": "All lines of one journal entry with totals.",
         "parameters": {"type": "object", "properties": {"journal_id": {"type": "string"}}, "required": ["journal_id"], "additionalProperties": False}},
        {"name": "account_info", "description": "Chart-of-accounts and trial-balance evidence for an account id, plus neighbouring account ids and categories.",
         "parameters": {"type": "object", "properties": {"account_id": {"type": "string"}}, "required": ["account_id"], "additionalProperties": False}},
        {"name": "tb_compare", "description": "Ledger net for an account versus the trial-balance closing balance.",
         "parameters": {"type": "object", "properties": {"account_id": {"type": "string"}}, "required": ["account_id"], "additionalProperties": False}},
        {"name": "find_bank_movements", "description": "Bank rows with exactly this absolute amount, optionally within window_days of a date (YYYY-MM-DD).",
         "parameters": {"type": "object", "properties": {"amount": {"type": "string"}, "around_date": {"type": "string"}, "window_days": {"type": "integer"}},
                        "required": ["amount", "around_date", "window_days"], "additionalProperties": False}},
        {"name": "find_bills", "description": "Supplier bills / invoices, filtered by pseudonymised party (e.g. Party-2) and/or amount.",
         "parameters": {"type": "object", "properties": {"party": {"type": "string"}, "amount": {"type": "string"}}, "required": ["party", "amount"], "additionalProperties": False}},
        {"name": "monthly_totals", "description": "Net movement per month for an account.",
         "parameters": {"type": "object", "properties": {"account_id": {"type": "string"}}, "required": ["account_id"], "additionalProperties": False}},
        {"name": "related_findings", "description": "Other findings that share records with this finding.",
         "parameters": {"type": "object", "properties": {"finding_id": {"type": "string"}}, "required": ["finding_id"], "additionalProperties": False}},
    ]

    def execute(self, name: str, args: dict):
        self.calls += 1
        fn = {s["name"]: getattr(self, s["name"]) for s in self.SPECS}.get(name)
        if not fn:
            return json.dumps({"error": f"unknown tool {name}"}), []
        try:
            args = {k: v for k, v in (args or {}).items() if v not in (None, "")}
            res, ev = fn(**args)
        except TypeError as e:
            return json.dumps({"error": f"bad arguments: {e}"}), []
        return json.dumps(res, default=str), ev
