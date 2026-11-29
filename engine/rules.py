"""Deterministic accounting rule registry.

The LLM is never the rule engine. Each rule declares its basis and source
(principle / auditing standard / data contract / heuristic / destination),
what data it needs, severity, and whether an open finding blocks a
"ready" export. Heuristic rules flag for investigation; they never assert
error or fraud.
"""
from __future__ import annotations

import re
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from math import log10

from .schema import NORMAL_BALANCE
from .util import fmt_cents, short_hash

SRC = {
    "double_entry": "Double-entry bookkeeping: every journal's debits equal its credits (OpenStax, Principles of Accounting Vol. 1, ch. 3 'Analyzing and Recording Transactions'; https://openstax.org/details/books/principles-financial-accounting)",
    "trial_balance": "Trial balance: total debits equal total credits; ledger balances agree with the trial balance (OpenStax, Principles of Accounting Vol. 1, ch. 3-4; https://openstax.org/details/books/principles-financial-accounting)",
    "normal_balance": "Normal balances: assets/expenses carry debit balances; liabilities/equity/revenue carry credit balances (OpenStax, Principles of Accounting Vol. 1, ch. 3)",
    "as2401": "PCAOB AS 2401.61 — characteristics of inappropriate journal entries: unusual or seldom-used accounts, period-end entries with little or no description, round numbers (https://pcaobus.org/oversight/standards/auditing-standards/details/AS2401)",
    "isa240": "ISA 240 (Revised) — testing the appropriateness of journal entries; IAASB",
    "isa520": "ISA 520 Analytical Procedures — investigate fluctuations inconsistent with other information (IAASB). Statistical heuristic, not proof of error.",
    "benford": "Benford's law first-digit test (Nigrini, 'Benford's Law', Wiley 2012). Heuristic; requires a large sample.",
    "dup_payment": "Duplicate-payment testing of disbursements (same payee, amount and close dates) — standard accounts-payable audit analytic (see AS 2401.61 and ACFE Fraud Examiners Manual, billing schemes). Same party/date/amount alone does not prove duplication.",
    "contract": "LedgerLint canonical data contract (docs/CONTRACTS.md, spec §7): required fields, exact decimal amounts, valid dates, unique identifiers",
    "period": "Period cut-off: transactions belong to the declared reporting period (accrual cut-off principle, OpenStax ch. 4)",
    "bank_rec": "Bank reconciliation: cash ledger movements agree with independent bank evidence (OpenStax, Principles of Accounting Vol. 1, ch. 8 'Fraud, Internal Controls, and Cash')",
    "csv_injection": "OWASP CSV Injection guidance + prompt-injection hygiene: spreadsheet cells are untrusted data (https://owasp.org/www-community/attacks/CSV_Injection)",
    "qbo_coa": "QuickBooks Online Canada — Import chart of accounts: Account Name, Type, Detail Type required; subaccounts as Parent:Sub (https://quickbooks.intuit.com/learn-support/en-ca/help-article/import-export-files/import-chart-accounts-quickbooks-online/L9Res1eb1_CA_en_CA)",
    "qbo_je": "QuickBooks Online Canada — Import journal entries: line accounts must exist; A/P and A/R lines need a Name (https://quickbooks.intuit.com/learn-support/en-ca/help-article/import-export-files/import-journal-entries-quickbooks-online/L4tQBwbs7_CA_en_CA)",
}


@dataclass
class Rule:
    id: str
    group: str
    title: str
    severity: str
    blocking: bool
    basis_type: str  # principle|standard|data_contract|heuristic|destination
    source: str
    needs: tuple = ()
    investigable: bool = False
    fn: object = None


REGISTRY: dict[str, Rule] = {}


def rule(id, group, title, severity, blocking, basis_type, source, needs=(), investigable=False):
    def deco(fn):
        REGISTRY[id] = Rule(id, group, title, severity, blocking, basis_type, SRC[source], tuple(needs), investigable, fn)
        return fn
    return deco


# ------------------------------------------------------------------ context

@dataclass
class Ctx:
    snap: dict
    settings: dict
    files: list
    sheet_meta: dict = field(default_factory=dict)
    accounts: list = field(default_factory=list)
    acct_by_id: dict = field(default_factory=dict)
    lines: list = field(default_factory=list)
    journals: dict = field(default_factory=dict)
    tb: list = field(default_factory=list)
    bank: list = field(default_factory=list)
    bills: list = field(default_factory=list)
    parties: list = field(default_factory=list)

    @classmethod
    def build(cls, snap, settings, files):
        c = cls(snap, settings or {}, files or [])
        for f in c.files:
            for sh in f["sheets"]:
                c.sheet_meta[sh["sheet_id"]] = (f["name"], sh["name"], sh)
        act = lambda store: [r for r in snap.get(store, {}).values() if r.get("status") == "active"]  # noqa: E731
        c.accounts = act("accounts")
        for a in c.accounts:
            c.acct_by_id.setdefault(a["account_id"], []).append(a)
        c.lines = act("lines")
        for ln in c.lines:
            c.journals.setdefault(ln["journal_id"], []).append(ln)
        c.tb = act("tb")
        c.bank = act("bank")
        c.bills = act("bills")
        c.parties = act("parties")
        return c

    def ev(self, rec, fld, value=None):
        s = rec["src"][0] if rec.get("src") else None
        if not s:
            return {"rid": rec["rid"], "file": "(derived)", "sheet": "", "row": None, "field": fld, "value": value if value is not None else rec.get(fld)}
        fname, sname, _ = self.sheet_meta.get(s["sheet_id"], ("?", "?", None))
        v = rec.get(fld) if value is None else value
        if isinstance(v, int) and fld in ("debit", "credit", "amount", "closing", "opening", "total"):
            v = fmt_cents(v)
        return {"rid": rec["rid"], "file": fname, "sheet": sname, "row": s["row"] + 1, "field": fld, "value": v}

    def has(self, need):
        return {
            "accounts": bool(self.accounts), "lines": bool(self.lines), "tb": bool(self.tb), "bank": bool(self.bank),
            "bills": bool(self.bills), "period": bool(self.settings.get("period_start") and self.settings.get("period_end")),
            "opening": any(t.get("opening") is not None for t in self.tb), "large_sample": len(self.lines) >= 500,
        }[need]


def F(r: Rule, affected, message, evidence, key="", amount=None, facts=None, severity=None, blocking=None, title=None):
    aff = sorted(set(affected))
    return {
        "id": "F-" + short_hash([r.id, key if key else aff], 8),  # stable across unrelated changes
        "rule_id": r.id, "title": title or r.title, "severity": severity or r.severity, "group": r.group,
        "message": message, "affected": aff, "amount_cents": amount, "evidence": evidence[:12],
        "blocking": r.blocking if blocking is None else blocking, "investigable": r.investigable, "facts": facts or {},
        "status": "open",
    }


def _issues(ctx, codes):
    for store in ("lines", "accounts", "tb", "bank", "bills"):
        for rec in ctx.snap.get(store, {}).values():
            if rec.get("status") != "active":
                continue
            for iss in rec.get("issues", []):
                if iss["code"] in codes:
                    yield store, rec, iss


# ------------------------------------------------------------------ Parsing

@rule("P01", "Parsing", "Missing required value", "high", True, "data_contract", "contract", ["lines"])
def p01(ctx, r):
    out = []
    for ln in ctx.lines:
        miss = [f for f in ("journal_id", "account_id") if not str(ln.get(f) or "").strip()]
        if any(i["code"] == "MISSING" and i["field"] == "date" for i in ln.get("issues", [])):
            miss.append("date")
        if miss:
            out.append(F(r, [ln["rid"]], f"Journal line is missing {', '.join(miss)}", [ctx.ev(ln, m) for m in miss], key=ln["rid"] + ",".join(miss)))
    for a in ctx.accounts:
        miss = [f for f in ("account_id", "name") if not str(a.get(f) or "").strip()]
        if miss:
            out.append(F(r, [a["rid"]], f"Account is missing {', '.join(miss)}", [ctx.ev(a, m) for m in miss], key=a["rid"] + ",".join(miss)))
    return out


@rule("P02", "Parsing", "Invalid date", "high", True, "data_contract", "contract", ["lines"], investigable=True)
def p02(ctx, r):
    out = []
    by_j = defaultdict(list)
    for store, rec, iss in _issues(ctx, {"INVALID_DATE"}):
        if store == "lines":
            by_j[rec["journal_id"]].append((rec, iss))
        else:
            out.append(F(r, [rec["rid"]], f"'{iss['raw']}' is not a valid date in the declared format", [ctx.ev(rec, iss["field"], iss["raw"])]))
    for jid, items in by_j.items():
        out.append(F(r, [x[0]["rid"] for x in items], f"Journal {jid}: '{items[0][1]['raw']}' is not a valid calendar date; no date will be guessed",
                     [ctx.ev(x[0], "date", x[1]["raw"]) for x in items], key=jid,
                     facts={"journal_id": jid, "raw": items[0][1]["raw"], "amount_cents": sum(x[0]["debit"] for x in items)}))
    return out


@rule("P03", "Parsing", "Non-numeric amount", "high", True, "data_contract", "contract", ["lines"])
def p03(ctx, r):
    return [F(r, [rec["rid"]], f"'{iss['raw']}' in {iss['field']} is not a number", [ctx.ev(rec, iss["field"], iss["raw"])], key=rec["rid"] + iss["field"])
            for store, rec, iss in _issues(ctx, {"NONNUMERIC"})]


@rule("P04", "Parsing", "Ambiguous decimal or excess precision", "high", True, "data_contract", "contract", ["lines"])
def p04(ctx, r):
    return [F(r, [rec["rid"]], f"'{iss['raw']}': {'comma decimal separator — confirm locale' if iss['code'] == 'DECIMAL_AMBIGUOUS' else 'more than 2 decimals — rounding needs an explicit policy'}",
              [ctx.ev(rec, iss["field"], iss["raw"])], key=rec["rid"] + iss["field"])
            for store, rec, iss in _issues(ctx, {"DECIMAL_AMBIGUOUS", "EXCESS_PRECISION"})]


@rule("P05", "Parsing", "Duplicate column headers", "medium", False, "data_contract", "contract")
def p05(ctx, r):
    out = []
    for sid, (fname, sname, sh) in ctx.sheet_meta.items():
        if sh.get("duplicate_headers"):
            out.append(F(r, [], f"{fname} / {sname} has duplicate headers {sh['duplicate_headers']}; confirm which column holds the value",
                         [{"rid": "", "file": fname, "sheet": sname, "row": sh["header_row"] + 1, "field": "header", "value": ", ".join(sh["duplicate_headers"])}], key=sid))
    return out


@rule("P06", "Parsing", "Formula without cached value", "high", True, "data_contract", "contract")
def p06(ctx, r):
    out = []
    for sid, (fname, sname, sh) in ctx.sheet_meta.items():
        bad = [n for n in sh.get("notes", []) if n["code"] == "FORMULA_NO_CACHE"]
        if bad:
            out.append(F(r, [], f"{len(bad)} formula cell(s) in {fname} / {sname} have no cached value. LedgerLint never executes formulas; re-save the workbook as values.",
                         [{"rid": "", "file": fname, "sheet": sname, "row": n["row"] + 1, "field": f"col {n['col'] + 1}", "value": "(formula)"} for n in bad], key=sid))
    return out


@rule("P07", "Parsing", "Debit and credit both populated on one line", "medium", True, "data_contract", "contract", ["lines"])
def p07(ctx, r):
    return [F(r, [rec["rid"]], f"Line has both a debit and a credit ({iss['raw']}); the side is ambiguous", [ctx.ev(rec, "debit"), ctx.ev(rec, "credit")])
            for store, rec, iss in _issues(ctx, {"BOTH_SIDES"})]


@rule("P08", "Parsing", "Negative amount in debit/credit column", "medium", True, "data_contract", "contract", ["lines"])
def p08(ctx, r):
    return [F(r, [rec["rid"]], f"Negative value '{iss['raw']}' in {iss['field']} column under the debit/credit convention", [ctx.ev(rec, iss["field"])])
            for store, rec, iss in _issues(ctx, {"NEGATIVE_DR_CR"})]


# ------------------------------------------------------------------ Identity

def _acct_sig(a):
    return (a["name"].strip().lower(), a.get("category"), (a.get("parent_id") or "").strip())


@rule("I01", "Identity", "Duplicate account ID with conflicting attributes", "critical", True, "data_contract", "contract", ["accounts"])
def i01(ctx, r):
    out = []
    for aid, recs in ctx.acct_by_id.items():
        if len(recs) > 1 and len({_acct_sig(a) for a in recs}) > 1:
            out.append(F(r, [a["rid"] for a in recs], f"Account {aid!r} appears {len(recs)} times with different names/types",
                         [ctx.ev(a, "name") for a in recs], key=aid))
        elif len(recs) > 1:
            out.append(F(r, [a["rid"] for a in recs[1:]], f"Account {aid!r} is listed {len(recs)} times with identical attributes (duplicate representation)",
                         [ctx.ev(a, "name") for a in recs], key=aid, severity="medium", title="Duplicate account representation"))
    return out


def _line_sig(ln):
    return (ln["journal_id"], ln.get("line_id"), ln.get("date"), ln["account_id"].strip(), ln["debit"], ln["credit"], ln.get("description", "").strip(), ln.get("party", ""))


@rule("I02", "Identity", "Duplicate journal-line identity", "high", True, "data_contract", "contract", ["lines"], investigable=True)
def i02(ctx, r):
    out = []
    groups = defaultdict(list)
    for ln in ctx.lines:
        if ln.get("line_id"):
            groups[(ln["journal_id"], ln["line_id"])].append(ln)
    for (jid, lid), recs in groups.items():
        if len(recs) < 2:
            continue
        identical = len({_line_sig(x) for x in recs}) == 1
        out.append(F(r, [x["rid"] for x in recs],
                     (f"Journal {jid} line {lid} appears {len(recs)} times with identical content — consistent with an overlapping export of the same source line"
                      if identical else f"Journal {jid} line {lid} appears {len(recs)} times with CONFLICTING content"),
                     [ctx.ev(x, "debit" if x["debit"] else "credit") for x in recs], key=f"{jid}/{lid}",
                     amount=max(recs[0]["debit"], recs[0]["credit"]),
                     severity="high" if identical else "critical",
                     facts={"journal_id": jid, "line_id": lid, "identical": identical, "copies": len(recs)}))
    return out


@rule("I03", "Identity", "Account name collision", "medium", False, "data_contract", "contract", ["accounts"])
def i03(ctx, r):
    by_name = defaultdict(list)
    for a in ctx.accounts:
        if a["name"]:
            by_name[a["name"].strip().lower()].append(a)
    return [F(r, [a["rid"] for a in recs], f"{len(recs)} different account IDs share the name '{recs[0]['name']}'",
              [ctx.ev(a, "account_id") for a in recs], key=n)
            for n, recs in by_name.items() if len({a["account_id"].strip() for a in recs}) > 1]


@rule("I04", "Identity", "Duplicate counterparty ID", "medium", False, "data_contract", "contract", ["accounts"])
def i04(ctx, r):
    by = defaultdict(list)
    for p in ctx.parties:
        by[p["party_id"]].append(p)
    return [F(r, [p["rid"] for p in recs], f"Party ID {pid!r} appears {len(recs)} times", [ctx.ev(p, "name") for p in recs], key=pid)
            for pid, recs in by.items() if pid and len(recs) > 1 and len({p["name"] for p in recs}) > 1]


@rule("I05", "Identity", "Identifier has leading/trailing whitespace", "low", True, "data_contract", "contract", ["lines"])
def i05(ctx, r):
    out = []
    for store, fld in (("lines", "account_id"), ("accounts", "account_id"), ("tb", "account_id"), ("lines", "journal_id")):
        for rec in ctx.snap.get(store, {}).values():
            v = rec.get(fld)
            if rec.get("status") == "active" and isinstance(v, str) and v != v.strip() and v.strip():
                out.append(F(r, [rec["rid"]], f"{fld} {v!r} has surrounding whitespace; trimmed value {v.strip()!r}",
                             [ctx.ev(rec, fld, repr(v))], key=f"{rec['rid']}.{fld}", facts={"store": store, "field": fld, "raw": v, "trimmed": v.strip()}))
    return out


# ------------------------------------------------------------------ Relationships

def _ids(ctx):
    return set(ctx.acct_by_id)


@rule("R01", "Relationships", "Journal line references an account not in the chart of accounts", "critical", True, "principle", "double_entry", ["lines", "accounts"], investigable=True)
def r01(ctx, r):
    ids = _ids(ctx)
    stripped = {i.strip() for i in ids}
    miss = defaultdict(list)
    for ln in ctx.lines:
        a = ln["account_id"]
        if a and a not in ids and a.strip() not in stripped:
            miss[a.strip()].append(ln)
    return [F(r, [x["rid"] for x in recs], f"{len(recs)} line(s) post to account {aid!r}, which is not in the chart of accounts",
              [ctx.ev(x, "account_id") for x in recs], key=aid, amount=sum(x["debit"] + x["credit"] for x in recs),
              facts={"account_id": aid, "lines": len(recs)})
            for aid, recs in miss.items()]


@rule("R02", "Relationships", "Parent account missing", "high", True, "destination", "qbo_coa", ["accounts"])
def r02(ctx, r):
    ids = {i.strip() for i in _ids(ctx)}
    return [F(r, [a["rid"]], f"Account {a['account_id']} names parent {a['parent_id']!r}, which does not exist", [ctx.ev(a, "parent_id")], key=a["account_id"])
            for a in ctx.accounts if a.get("parent_id") and a["parent_id"].strip() not in ids]


@rule("R03", "Relationships", "Circular or self-referencing account hierarchy", "high", True, "destination", "qbo_coa", ["accounts"])
def r03(ctx, r):
    parent = {a["account_id"].strip(): (a.get("parent_id") or "").strip() for a in ctx.accounts}
    out, seen_cycles = [], set()
    for start in parent:
        path, cur = [], start
        while cur and cur in parent and cur not in path:
            path.append(cur)
            cur = parent[cur]
        if cur and cur in path:
            cyc = tuple(sorted(path[path.index(cur):]))
            if cyc in seen_cycles:
                continue
            seen_cycles.add(cyc)
            recs = [a for a in ctx.accounts if a["account_id"].strip() in cyc]
            out.append(F(r, [a["rid"] for a in recs], f"Account hierarchy cycle: {' -> '.join(cyc)}", [ctx.ev(a, "parent_id") for a in recs], key="|".join(cyc)))
    return out


@rule("R04", "Relationships", "Trial balance account not in chart of accounts", "medium", False, "principle", "trial_balance", ["tb", "accounts"])
def r04(ctx, r):
    ids = {i.strip() for i in _ids(ctx)}
    return [F(r, [t["rid"]], f"TB account {t['account_id']} ('{t['account_name']}') is not in the chart of accounts", [ctx.ev(t, "account_id")], key=t["account_id"])
            for t in ctx.tb if t["account_id"].strip() and t["account_id"].strip() not in ids]


@rule("R05", "Relationships", "Inactive account has postings", "low", False, "data_contract", "contract", ["lines", "accounts"])
def r05(ctx, r):
    inactive = {a["account_id"].strip() for a in ctx.accounts if a.get("active") is False}
    by = defaultdict(list)
    for ln in ctx.lines:
        if ln["account_id"].strip() in inactive:
            by[ln["account_id"].strip()].append(ln)
    return [F(r, [x["rid"] for x in recs], f"Account {aid} is marked inactive but has {len(recs)} posting(s)", [ctx.ev(x, "account_id") for x in recs], key=aid)
            for aid, recs in by.items()]


# ------------------------------------------------------------------ Journals

def journal_totals(lines):
    return sum(x["debit"] for x in lines), sum(x["credit"] for x in lines)


@rule("J01", "Journals", "Unbalanced journal entry", "critical", True, "principle", "double_entry", ["lines"], investigable=True)
def j01(ctx, r):
    out = []
    for jid, ls in ctx.journals.items():
        d, c = journal_totals(ls)
        if d != c:
            out.append(F(r, [x["rid"] for x in ls], f"Journal {jid}: debits {fmt_cents(d, True)} ≠ credits {fmt_cents(c, True)} (difference {fmt_cents(d - c, True)}). No balancing entry will be created.",
                         [ctx.ev(x, "debit" if x["debit"] else "credit") for x in ls], key=jid, amount=abs(d - c),
                         facts={"journal_id": jid, "debits": d, "credits": c, "difference": d - c, "lines": len(ls)}))
    return out


@rule("J02", "Journals", "Journal with a single line", "high", True, "principle", "double_entry", ["lines"])
def j02(ctx, r):
    return [F(r, [ls[0]["rid"]], f"Journal {jid} has only one line; a double-entry journal needs at least two", [ctx.ev(ls[0], "journal_id")], key=jid)
            for jid, ls in ctx.journals.items() if len(ls) == 1 and jid]


@rule("J03", "Journals", "Inconsistent dates within a journal", "medium", True, "destination", "qbo_je", ["lines"])
def j03(ctx, r):
    out = []
    for jid, ls in ctx.journals.items():
        ds = {x.get("date") for x in ls if x.get("date")}
        if len(ds) > 1:
            out.append(F(r, [x["rid"] for x in ls], f"Journal {jid} has lines dated {sorted(ds)}; one journal entry has one date", [ctx.ev(x, "date") for x in ls], key=jid))
    return out


@rule("J04", "Journals", "Zero-value journal line", "info", False, "data_contract", "contract", ["lines"])
def j04(ctx, r):
    zs = [ln for ln in ctx.lines if ln["debit"] == 0 and ln["credit"] == 0 and not ln.get("issues")]
    if not zs:
        return []
    return [F(r, [x["rid"] for x in zs], f"{len(zs)} line(s) carry no amount (often harmless; reviewed, not changed)", [ctx.ev(x, "debit") for x in zs[:12]], key="zero")]


@rule("J05", "Journals", "Mixed currencies within a journal", "high", True, "data_contract", "contract", ["lines"])
def j05(ctx, r):
    return [F(r, [x["rid"] for x in ls], f"Journal {jid} mixes currencies {sorted({x['currency'] for x in ls})}; multi-currency is out of MVP scope", [ctx.ev(x, "currency") for x in ls], key=jid)
            for jid, ls in ctx.journals.items() if len({x.get("currency") for x in ls}) > 1]


# ------------------------------------------------------------------ Period / scope

@rule("S01", "Period", "Entry outside the declared period", "high", True, "principle", "period", ["lines", "period"])
def s01(ctx, r):
    ps, pe = ctx.settings["period_start"], ctx.settings["period_end"]
    bad = defaultdict(list)
    for ln in ctx.lines:
        if ln.get("date") and not (ps <= ln["date"] <= pe):
            bad[ln["journal_id"]].append(ln)
    return [F(r, [x["rid"] for x in ls], f"Journal {jid} dated {ls[0]['date']} is outside {ps}..{pe}", [ctx.ev(x, "date") for x in ls], key=jid)
            for jid, ls in bad.items()]


@rule("S02", "Period", "Currency differs from the declared currency", "medium", True, "data_contract", "contract", ["lines"])
def s02(ctx, r):
    cur = (ctx.settings.get("currency") or "CAD").upper()
    bad = [ln for ln in ctx.lines if ln.get("currency") and ln["currency"] != cur]
    if not bad:
        return []
    return [F(r, [x["rid"] for x in bad], f"{len(bad)} line(s) are not in the declared currency {cur}; LedgerLint never converts currency silently", [ctx.ev(x, "currency") for x in bad], key=cur)]


# ------------------------------------------------------------------ Reconciliation

def gl_net_by_account(snap, include_quarantined=True):
    net = defaultdict(int)
    for ln in snap.get("lines", {}).values():
        if ln["status"] == "active" or (include_quarantined and ln["status"] == "quarantined"):
            net[ln["account_id"].strip()] += ln["debit"] - ln["credit"]
    return net


def quarantined_imbalance(snap):
    by = defaultdict(lambda: [0, 0])
    for ln in snap.get("lines", {}).values():
        if ln["status"] == "quarantined":
            by[ln["journal_id"]][0] += ln["debit"]
            by[ln["journal_id"]][1] += ln["credit"]
    return {j: d - c for j, (d, c) in by.items() if d != c}


@rule("C01", "Reconciliation", "Ledger total does not agree with trial balance", "high", True, "principle", "trial_balance", ["lines", "tb"], investigable=True)
def c01(ctx, r):
    net = gl_net_by_account(ctx.snap)
    out = []
    q_imb = quarantined_imbalance(ctx.snap)
    mism = []
    for t in ctx.tb:
        aid = t["account_id"].strip()
        if t.get("closing") is None:
            continue
        expected = t["closing"]  # closing per TB; GL is assumed to contain the whole period incl. opening journal
        if t.get("opening") is not None:
            expected = t["closing"] - t["opening"]
        diff = net.get(aid, 0) - expected
        if diff:
            mism.append((t, aid, diff))
    total_diff = sum(d for _, _, d in mism)
    explained = bool(mism) and q_imb and sum(q_imb.values()) == total_diff and len(mism) <= len(q_imb) * 2
    for t, aid, diff in mism:
        lines = [ln for ln in ctx.lines if ln["account_id"].strip() == aid]
        out.append(F(r, [t["rid"]] + [x["rid"] for x in lines][:50],
                     f"Account {aid}: ledger net {fmt_cents(net.get(aid, 0), True)} vs trial balance {fmt_cents(t['closing'], True)} (difference {fmt_cents(diff, True)})"
                     + (" — consistent with the withheld unbalanced journal(s) " + ", ".join(q_imb) + "; no line will be fabricated" if explained else ""),
                     [ctx.ev(t, "closing")] + [ctx.ev(x, "debit" if x["debit"] else "credit") for x in lines[:6]], key=aid, amount=abs(diff),
                     severity="info" if explained else None, blocking=False if explained else None,
                     facts={"account_id": aid, "gl_net": net.get(aid, 0), "tb_closing": t["closing"], "difference": diff, "explained_by_withheld": bool(explained)}))
    return out


@rule("C02", "Reconciliation", "Trial balance does not balance", "high", True, "principle", "trial_balance", ["tb"])
def c02(ctx, r):
    tot = sum(t["closing"] or 0 for t in ctx.tb)
    if tot == 0:
        return []
    return [F(r, [t["rid"] for t in ctx.tb], f"Trial balance debits and credits differ by {fmt_cents(tot, True)}", [ctx.ev(t, "closing") for t in ctx.tb[:8]], key="tb", amount=abs(tot))]


@rule("C03", "Reconciliation", "Ledger control totals: debits ≠ credits", "high", False, "principle", "double_entry", ["lines"])
def c03(ctx, r):
    d, c = journal_totals(ctx.lines)
    if d == c:
        return []
    return [F(r, [], f"Across all active lines, debits {fmt_cents(d, True)} ≠ credits {fmt_cents(c, True)}; see unbalanced-journal findings for the cause", [], key="gl", amount=abs(d - c),
              facts={"debits": d, "credits": c})]


@rule("C04", "Reconciliation", "Opening balance + movement ≠ closing", "high", True, "principle", "trial_balance", ["lines", "tb", "opening"])
def c04(ctx, r):
    net = gl_net_by_account(ctx.snap)
    return [F(r, [t["rid"]], f"Account {t['account_id']}: opening {fmt_cents(t['opening'], True)} + ledger movement {fmt_cents(net.get(t['account_id'].strip(), 0), True)} ≠ closing {fmt_cents(t['closing'], True)}",
              [ctx.ev(t, "opening"), ctx.ev(t, "closing")], key=t["account_id"])
            for t in ctx.tb if t.get("opening") is not None and t.get("closing") is not None and t["opening"] + net.get(t["account_id"].strip(), 0) != t["closing"]]


def cash_accounts(ctx):
    out = []
    for a in ctx.accounts:
        n = (a["name"] + " " + (a.get("subtype") or "")).lower()
        if a.get("category") == "Asset" and re.search(r"bank|chequing|checking|cash", n):
            if any(ln["account_id"].strip() == a["account_id"].strip() for ln in ctx.lines):
                out.append(a["account_id"].strip())
    return out


def match_bank(ctx, window_days=3):
    """Greedy one-to-one match of cash-account lines to bank rows by exact amount and date window."""
    cash = set(cash_accounts(ctx))
    gl = [ln for ln in ctx.lines if ln["account_id"].strip() in cash and ln.get("date")]
    bank = [b for b in ctx.bank if b.get("date") and b.get("amount") is not None]
    used, pairs, unmatched_gl = set(), [], []
    for ln in sorted(gl, key=lambda x: x["date"]):
        amt = ln["debit"] - ln["credit"]
        d = date.fromisoformat(ln["date"])
        best = None
        for b in bank:
            if b["rid"] in used or b["amount"] != amt:
                continue
            gap = abs((date.fromisoformat(b["date"]) - d).days)
            if gap <= window_days and (best is None or gap < best[0]):
                best = (gap, b)
        if best:
            used.add(best[1]["rid"])
            pairs.append((ln, best[1], best[0]))
        else:
            unmatched_gl.append(ln)
    unmatched_bank = [b for b in bank if b["rid"] not in used]
    return pairs, unmatched_gl, unmatched_bank, sorted(cash)


@rule("C05", "Reconciliation", "Cash ledger movement not supported by bank evidence", "medium", False, "principle", "bank_rec", ["lines", "bank", "accounts"])
def c05(ctx, r):
    pairs, ugl, ubank, cash = match_bank(ctx)
    out = []
    # opening-balance journals are not bank movements
    ugl = [x for x in ugl if "opening" not in (x.get("description") or "").lower()]
    if ugl:
        out.append(F(r, [x["rid"] for x in ugl], f"{len(ugl)} cash-account line(s) have no matching bank movement (±3 days, exact amount)",
                     [ctx.ev(x, "debit" if x["debit"] else "credit") for x in ugl], key="gl"))
    if ubank:
        out.append(F(r, [x["rid"] for x in ubank], f"{len(ubank)} bank movement(s) have no matching cash-account line", [ctx.ev(x, "amount") for x in ubank], key="bank"))
    return out


# ------------------------------------------------------------------ Anomalies (heuristics: investigate, never assert)

EXPENSE_LIKE = {"Expense"}


@rule("A01", "Anomalies", "Possible duplicate payment", "high", True, "heuristic", "dup_payment", ["lines"], investigable=True)
def a01(ctx, r):
    cats = {a["account_id"].strip(): a.get("category") for a in ctx.accounts}
    cands = []
    for jid, ls in ctx.journals.items():
        party = next((x["party"] for x in ls if x.get("party")), "")
        for x in ls:
            if x["debit"] > 0 and cats.get(x["account_id"].strip()) in EXPENSE_LIKE and party and x.get("date"):
                cands.append((party.lower(), x["debit"], x["date"], jid, x))
    groups = defaultdict(list)
    for c in cands:
        groups[(c[0], c[1])].append(c)
    out = []
    for (party, amt), items in groups.items():
        items.sort(key=lambda z: z[2])
        cluster = []
        for it in items:
            if cluster and (date.fromisoformat(it[2]) - date.fromisoformat(cluster[-1][2])).days > 7:
                if len({c[3] for c in cluster}) > 1:
                    out.append(cluster)
                cluster = []
            cluster.append(it)
        if len({c[3] for c in cluster}) > 1:
            out.append(cluster)
    res = []
    for cl in out:
        jids = sorted({c[3] for c in cl})
        res.append(F(r, [c[4]["rid"] for c in cl], f"{len(jids)} payments of {fmt_cents(cl[0][1], True)} to {cl[0][4]['party']} within 7 days ({', '.join(jids)}). Identical party/amount/date alone does not prove duplication.",
                     [ctx.ev(c[4], "debit") for c in cl], key="|".join(jids), amount=cl[0][1] * (len(jids) - 1),
                     facts={"party": cl[0][4]["party"], "amount_cents": cl[0][1], "journals": jids, "dates": [c[2] for c in cl], "account_id": cl[0][4]["account_id"].strip()}))
    return res


@rule("A02", "Anomalies", "Unusual monthly expense fluctuation", "medium", False, "heuristic", "isa520", ["lines", "accounts"], investigable=True)
def a02(ctx, r):
    cats = {a["account_id"].strip(): a for a in ctx.accounts}
    by = defaultdict(lambda: defaultdict(int))
    lines_by = defaultdict(list)
    for ln in ctx.lines:
        a = cats.get(ln["account_id"].strip())
        if a and a.get("category") == "Expense" and ln.get("date"):
            m = ln["date"][:7]
            by[a["account_id"].strip()][m] += ln["debit"] - ln["credit"]
            lines_by[(a["account_id"].strip(), m)].append(ln)
    out = []
    for aid, months in by.items():
        if len(months) < 3:
            continue
        for m, v in months.items():
            others = [x for k, x in months.items() if k != m]
            med = statistics.median(others)
            if med > 0 and v > 2.5 * med and v - med > 100000:
                ls = lines_by[(aid, m)]
                out.append(F(r, [x["rid"] for x in ls], f"{cats[aid]['name']} ({aid}) in {m} is {fmt_cents(v, True)} vs a median of {fmt_cents(int(med), True)} for other months. An outlier is not an error; supporting evidence is checked.",
                             [ctx.ev(x, "debit") for x in ls], key=f"{aid}/{m}", amount=v - int(med),
                             facts={"account_id": aid, "month": m, "month_total": v, "median_other_months": int(med), "monthly": dict(months)}))
    return out


INJECTION_RE = re.compile(r"ignore (all |any )?(previous|prior) instructions|system prompt|you are (now )?an? (ai|assistant)|approve all|mark (every|all) finding", re.I)


@rule("A03", "Data safety", "Instruction-like or formula text in a cell", "info", False, "heuristic", "csv_injection", ["lines"])
def a03(ctx, r):
    out = []
    for store in ("lines", "accounts", "bank", "bills", "parties"):
        for rec in ctx.snap.get(store, {}).values():
            for fld in ("description", "name", "party", "reference"):
                v = rec.get(fld)
                if isinstance(v, str) and (INJECTION_RE.search(v) or (v[:1] in ("=", "+", "@") and len(v) > 1)):
                    out.append(F(r, [rec["rid"]], f"Cell text looks like an instruction or formula: {v[:80]!r}. It is treated strictly as data: agents cannot act on it and reports neutralise formulas.",
                                 [ctx.ev(rec, fld)], key=f"{rec['rid']}.{fld}"))
    return out


CONTRA_RE = re.compile(r"accumulated|allowance|contra|drawings|discounts? (given|allowed)|returns and allowances", re.I)


@rule("A04", "Anomalies", "Balance opposite to the account's normal side", "low", False, "principle", "normal_balance", ["lines", "accounts"])
def a04(ctx, r):
    net = gl_net_by_account(ctx.snap, include_quarantined=False)
    out = []
    for a in ctx.accounts:
        cat = a.get("category")
        if cat not in NORMAL_BALANCE or CONTRA_RE.search(a.get("name") or ""):
            continue  # contra accounts (accumulated depreciation, allowances, drawings) normally sit on the opposite side
        v = net.get(a["account_id"].strip(), 0)
        if (NORMAL_BALANCE[cat] == "debit" and v < 0) or (NORMAL_BALANCE[cat] == "credit" and v > 0):
            out.append(F(r, [a["rid"]], f"{a['name']} ({cat}) has a {'credit' if v < 0 else 'debit'} balance of {fmt_cents(abs(v), True)}; may be legitimate (e.g. overdraft, refund) — review",
                         [ctx.ev(a, "name")], key=a["account_id"], amount=abs(v)))
    return out


@rule("A05", "Anomalies", "Period-end round-amount entry without description", "medium", False, "standard", "as2401", ["lines", "period"], investigable=True)
def a05(ctx, r):
    pe = ctx.settings.get("period_end")
    out = []
    end = date.fromisoformat(pe)
    for jid, ls in ctx.journals.items():
        d = ls[0].get("date")
        if not d:
            continue
        near_end = 0 <= (end - date.fromisoformat(d)).days <= 2
        round_amt = all((x["debit"] + x["credit"]) % 100000 == 0 for x in ls if x["debit"] + x["credit"])
        no_desc = all(not (x.get("description") or "").strip() for x in ls)
        if near_end and round_amt and no_desc:
            out.append(F(r, [x["rid"] for x in ls], f"Journal {jid} on {d}: period-end, round amounts, no description — AS 2401.61 characteristics. Supporting documentation should be requested; this is not an accusation.",
                         [ctx.ev(x, "debit" if x["debit"] else "credit") for x in ls], key=jid, amount=journal_totals(ls)[0],
                         facts={"journal_id": jid, "date": d, "amount_cents": journal_totals(ls)[0]}))
    return out


BENFORD = [log10(1 + 1 / d) for d in range(1, 10)]


@rule("A06", "Anomalies", "First-digit distribution deviates from Benford's law", "info", False, "heuristic", "benford", ["lines", "large_sample"])
def a06(ctx, r):
    digits = [int(str(x["debit"] or x["credit"])[0]) for x in ctx.lines if (x["debit"] or x["credit"]) >= 1000]
    if len(digits) < 500:
        return []
    obs = [digits.count(d) / len(digits) for d in range(1, 10)]
    mad = sum(abs(o - e) for o, e in zip(obs, BENFORD)) / 9
    if mad <= 0.015:  # Nigrini: > 0.015 = nonconformity for first digits
        return []
    return [F(r, [], f"First-digit mean absolute deviation {mad:.4f} exceeds 0.015 (nonconformity) across {len(digits)} amounts. Population-level signal only.", [], key="benford", facts={"mad": mad})]


# ------------------------------------------------------------------ Destination (QuickBooks Online Canada profile)

def _qbo():
    try:
        from .destinations import qbo_ca
        return qbo_ca
    except Exception:  # destination module unavailable -> rule not applicable
        return None


@rule("D01", "Destination", "Account has no QuickBooks type / detail type", "high", True, "destination", "qbo_coa", ["accounts"])
def d01(ctx, r):
    q = _qbo()
    if not q:
        return []
    ov = ctx.settings.get("_qbo_overrides", {})
    out = []
    for a in ctx.accounts:
        p = ov.get(a["account_id"]) or q.propose_account_type(a)
        if not p or not p.get("type") or not p.get("detail"):
            out.append(F(r, [a["rid"]], f"Account {a['account_id']} '{a['name']}' (source class {a.get('category_raw')!r}) has no QuickBooks Type/Detail Type; choose one in the Export studio",
                         [ctx.ev(a, "category_raw")], key=a["account_id"]))
    return out


@rule("D02", "Destination", "Duplicate destination account name", "high", True, "destination", "qbo_coa", ["accounts"])
def d02(ctx, r):
    by = defaultdict(list)
    for a in ctx.accounts:
        by[a["name"].strip().lower()].append(a)
    return [F(r, [a["rid"] for a in v], f"QuickBooks needs unique account names; '{v[0]['name']}' is used by {len(v)} accounts", [ctx.ev(a, "name") for a in v], key=k)
            for k, v in by.items() if k and len({a["account_id"].strip() for a in v}) > 1]


@rule("D03", "Destination", "A/R or A/P journal lines outside tested QBO scope", "info", False, "destination", "qbo_je", ["lines", "accounts"])
def d03(ctx, r):
    arap = {a["account_id"].strip() for a in ctx.accounts if re.search(r"receivable|payable", a["name"], re.I) and "gst" not in a["name"].lower() and "hst" not in a["name"].lower()}
    js = sorted({ln["journal_id"] for ln in ctx.lines if ln["account_id"].strip() in arap})
    if not js:
        return []
    ls = [ln for ln in ctx.lines if ln["journal_id"] in js]
    return [F(r, [x["rid"] for x in ls], f"{len(js)} journal(s) touch A/R or A/P ({', '.join(js)}). QuickBooks requires a customer/supplier Name on those lines; this counterparty mapping is not yet tested, so these journals are withheld from the ready QBO export (available in generic export).",
              [ctx.ev(x, "account_id") for x in ls], key="|".join(js), facts={"journals": js})]


# ------------------------------------------------------------------ runner

def run_rules(snap, settings, files):
    ctx = Ctx.build(snap, settings, files)
    findings, executed, na = [], [], []
    for rid, r in REGISTRY.items():
        if not all(ctx.has(n) for n in r.needs):
            na.append(rid)
            continue
        executed.append(rid)
        findings.extend(r.fn(ctx, r))
    return findings, executed, na, ctx


def catalog():
    return [{"id": r.id, "group": r.group, "title": r.title, "basis": r.basis_type, "basis_type": r.basis_type, "source": r.source,
             "severity": r.severity, "blocking": r.blocking, "needs": list(r.needs)} for r in REGISTRY.values()]
