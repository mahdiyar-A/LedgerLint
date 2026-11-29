"""Input mapping: profile sheets, propose recipes (deterministic tier), validate
recipes and normalize source rows into canonical records.

Recognition tiers (spec §6): (1) exact alias / known schema, (2) token and
value-type heuristics, (3) AI mapping agent (engine/agents/mapping_agent.py)
which only proposes; this module validates every proposal the same way.
"""
from __future__ import annotations

import re

from .schema import FIELDS, RECORD_TYPES, field_kind, normalize_category, required_ok
from .util import AmountError, detect_date_formats, iso, parse_amount_cents, parse_date, short_hash

AUTO_CONFIRM_THRESHOLD = 0.95  # spec §9: >=0.95 may route known non-monetary mappings automatically

FILENAME_HINTS = [
    (re.compile(r"coa|chart|accounts?\b|account.list", re.I), "account"),
    (re.compile(r"\bgl\b|ledger|journal|_gl|gl_", re.I), "journal_line"),
    (re.compile(r"\btb\b|trial", re.I), "trial_balance"),
    (re.compile(r"bank|statement", re.I), "bank"),
    (re.compile(r"vendor|customer|supplier|part(y|ies)|contacts", re.I), "party"),
    (re.compile(r"bill|invoice|payable", re.I), "bill"),
]


def norm_header(h: str) -> str:
    s = str(h).strip().lower()
    s = re.sub(r"[_\-./\\]+", " ", s)
    s = re.sub(r"[()\[\]:]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def data_row_indices(sheet: dict, header_row: int | None = None) -> list[int]:
    hr = sheet["header_row"] if header_row is None else header_row
    out = []
    for i, cls in enumerate(sheet["row_classes"]):
        if i > hr and cls["cls"] == "data":
            out.append(i)
    return out


def column_values(sheet: dict, col: int, limit: int | None = 200) -> list[str]:
    idx = data_row_indices(sheet)
    if limit:
        idx = idx[:limit]
    return [sheet["rows"][i][col] if col < len(sheet["rows"][i]) else "" for i in idx]


def profile_column(values: list[str]) -> dict:
    ne = [v for v in values if str(v).strip() != ""]
    n = len(ne) or 1
    amt_ok = 0
    for v in ne:
        try:
            parse_amount_cents(v)
            amt_ok += 1
        except AmountError:
            pass
    dd = detect_date_formats(ne)
    best_date = max(dd["parse_rate"].values()) if dd["parse_rate"] else 0.0
    return {
        "blank_rate": 1 - len(ne) / (len(values) or 1),
        "amount_rate": amt_ok / n,
        "date_rate": best_date,
        "unique_rate": len(set(ne)) / n,
        "date_candidates": dd["candidates"],
        "shape": shape_of(ne[:3]),
    }


def shape_of(samples: list[str]) -> list[str]:
    """Redacted value shapes for agent prompts: digits->9, letters->a/A."""
    out = []
    for s in samples:
        t = re.sub(r"[0-9]", "9", str(s))
        t = re.sub(r"[a-z]", "a", t)
        t = re.sub(r"[A-Z]", "A", t)
        out.append(t[:24])
    return out


def _alias_score(header_n: str, alias_n: str) -> float:
    if header_n == alias_n:
        return 0.97
    ht, at = set(header_n.split()), set(alias_n.split())
    if at and at <= ht and len(at) >= 1 and len(alias_n) > 2:
        return 0.82
    if ht and ht <= at and len(header_n) > 2:
        return 0.75
    return 0.0


def _kind_fit(kind: str, prof: dict) -> float:
    if kind == "date":
        return 0.0 if prof["date_rate"] >= 0.8 else (-0.25 if prof["date_rate"] >= 0.4 else -0.6)
    if kind == "amount":
        return 0.0 if prof["amount_rate"] >= 0.85 else -0.5
    return 0.0


def _side(raw):
    s = str(raw or "").strip().lower()
    return "debit" if s in ("debit", "dr", "d", "debit balance") else ("credit" if s in ("credit", "cr", "c", "credit balance") else None)


ENTRY_TYPES = {"standard": ("standard", "regular", "normal", "general", "std"), "adjusting": ("adjusting", "adjustment", "adj", "aje"),
               "closing": ("closing", "close", "year end close", "yearend"), "reversing": ("reversing", "reversal", "reverse", "rev"),
               "opening": ("opening", "opening balance", "open", "ob", "beginning balance")}


def _entry_type(raw):
    s = str(raw or "").strip().lower()
    if not s:
        return None
    for k, al in ENTRY_TYPES.items():
        if s in al:
            return k
    return "other"


def propose_deterministic(sheet: dict, filename: str = "") -> dict:
    headers = sheet["headers"]
    profiles = [profile_column(column_values(sheet, i)) for i in range(len(headers))]
    hn = [norm_header(h) for h in headers]
    best = None
    for rt in RECORD_TYPES:
        if rt == "ignore":
            continue
        cands = []
        for ci, h in enumerate(hn):
            if not h:
                continue
            for field, (kind, aliases) in FIELDS[rt].items():
                s = max([_alias_score(h, norm_header(a)) for a in aliases + [field.replace("_", " ")]] or [0])
                if s <= 0:
                    continue
                s = max(0.0, s + _kind_fit(kind, profiles[ci]))
                if s > 0.3:
                    cands.append((s, ci, field))
        cands.sort(key=lambda x: -x[0])
        used_c, used_f, fmap, conf = set(), set(), {}, {}
        for s, ci, field in cands:
            if ci in used_c or field in used_f:
                continue
            used_c.add(ci)
            used_f.add(field)
            fmap[headers[ci]] = field
            conf[headers[ci]] = round(s, 2)
        ok, missing = required_ok(rt, set(fmap.values()))
        req_conf = sum(conf.values()) / max(len(conf), 1)
        score = (2.0 if ok else 0.0) + len(fmap) * 0.1 + req_conf
        for rx, hint in FILENAME_HINTS:
            if hint == rt and (rx.search(filename) or rx.search(sheet["name"])):
                score += 0.3
        # amount-only TB vs GL disambiguation: a GL needs a journal id column
        if best is None or score > best[0]:
            best = (score, rt, fmap, conf, ok, missing)
    score, rt, fmap, conf, ok, missing = best
    rt_conf = 0.97 if ok and min(conf.values() or [0]) >= 0.9 else (0.8 if ok else 0.4)
    if not ok:
        rt_conf = 0.3
    proposal = {
        "record_type": rt if ok else rt,
        "record_type_confidence": rt_conf,
        "field_map": fmap,
        "confidence": conf,
        "date_format_candidates": [],
        "needs": [],
        "source": "deterministic",
        "agent": None,
    }
    finish_proposal(sheet, proposal, profiles)
    weak = [f"'{h}' → {fmap[h]} ({c:.2f})" for h, c in conf.items() if c < AUTO_CONFIRM_THRESHOLD]
    if ok and weak:
        proposal["needs"].append("Below the 0.95 auto-confirm threshold: " + ", ".join(weak[:6]) + ". Confirm, change or unmap these columns")
    if not ok and len(fmap) < 2:
        proposal["record_type"] = "ignore"
        proposal["field_map"] = {}
        proposal["confidence"] = {}
        proposal["needs"] = ["This sheet does not look like financial records (no required fields found). Confirm 'ignore', or choose a record type and map columns manually"]
    elif not ok:
        proposal["needs"].insert(0, f"Could not establish required fields ({', '.join(missing)}); choose the record type and map columns manually")
    return proposal


def finish_proposal(sheet: dict, proposal: dict, profiles: list[dict] | None = None) -> dict:
    """Fill date-format candidates, sign convention and open questions."""
    headers = sheet["headers"]
    rt = proposal["record_type"]
    fmap = proposal["field_map"]
    inv = {v: k for k, v in fmap.items()}
    needs = proposal.setdefault("needs", [])
    # date format
    date_cols = [k for k, v in fmap.items() if field_kind(rt, v) == "date"]
    cands: list[str] = []
    for dc in date_cols:
        if dc in headers:
            dd = detect_date_formats(column_values(sheet, headers.index(dc), None))
            cands = dd["candidates"] if not cands else [c for c in cands if c in dd["candidates"]]
    proposal["date_format_candidates"] = cands
    if date_cols:
        if len(cands) == 1:
            proposal["date_format"] = cands[0]
        elif len(cands) > 1:
            proposal["date_format"] = None
            needs.append(f"Date format is ambiguous ({' vs '.join(cands)}); confirm which one the source uses")
        else:
            proposal["date_format"] = None
            needs.append("No date format parses at least 90% of values; choose one (unparseable rows become findings)")
    # sign convention
    sc = None
    if rt == "journal_line":
        if "debit" in inv or "credit" in inv:
            sc = "debit_credit_columns"
        elif "amount" in inv:
            needs.append(f"Column '{inv['amount']}' is a single signed amount; confirm whether positive means debit or credit")
    elif rt == "trial_balance":
        if "debit_balance" in inv or "credit_balance" in inv:
            sc = "debit_credit_columns"
        elif "closing" in inv:
            needs.append(f"Column '{inv['closing']}' is a signed balance; confirm whether positive means debit or credit")
    elif rt == "bank":
        if "withdrawal" in inv or "deposit" in inv:
            sc = "debit_credit_columns"
        elif "amount" in inv:
            needs.append(f"Column '{inv['amount']}' is a signed bank amount; confirm whether positive means deposit or withdrawal")
    proposal["sign_convention"] = sc
    if sheet.get("duplicate_headers"):
        needs.append(f"Duplicate column headers {sheet['duplicate_headers']}; confirm which column holds the value")
    return proposal


OPENING_RE = re.compile(r"\bopening\b|\bbeginning\b|\bprior\b|\bprevious\b|\bob\b|start(ing)? balance", re.I)
DATE_IN_NAME = re.compile(r"(20\d\d)[-_. ]?(0[1-9]|1[0-2])[-_. ]?([0-3]\d)?")


def assign_tb_roles(tb_sheets: list) -> None:
    """tb_sheets: [(filename, sheet, proposal)]. Decide which trial balance is the opening one.
    One TB: closing, unless its name says opening. Several: a name that says opening wins; otherwise the earliest date in
    the file name is the opening TB and the latest is the closing TB. Several TBs always need a person to confirm."""
    if not tb_sheets:
        return
    for fname, sh, prop in tb_sheets:
        prop["tb_role"] = "opening" if OPENING_RE.search(f"{fname} {sh['name']}") else "closing"
    if len(tb_sheets) == 1:
        return
    dated = []
    for fname, sh, prop in tb_sheets:
        m = DATE_IN_NAME.search(f"{fname} {sh['name']}")
        dated.append(((m.group(1), m.group(2), m.group(3) or "00") if m else None, fname, sh, prop))
    if not any(p["tb_role"] == "opening" for *_, p in dated) and all(d[0] for d in dated):
        dated.sort(key=lambda d: d[0])
        for i, (_, fname, sh, prop) in enumerate(dated):
            prop["tb_role"] = "opening" if i == 0 else ("closing" if i == len(dated) - 1 else "interim")
    for _, fname, sh, prop in dated:
        role = prop["tb_role"]
        prop.setdefault("needs", []).append(
            f"Several trial balances were uploaded; this one is proposed as the {role} trial balance"
            + (" (interim balances are kept but not reconciled)" if role == "interim" else "") + ". Confirm the role")


def proposal_to_recipe(sheet: dict, proposal: dict, currency: str = "CAD") -> dict:
    conf = proposal.get("confidence", {})
    auto = (
        proposal.get("record_type_confidence", 0) >= AUTO_CONFIRM_THRESHOLD
        and conf and min(conf.values()) >= AUTO_CONFIRM_THRESHOLD
        and not proposal.get("needs")
    )
    return {
        "record_type": proposal["record_type"],
        "header_row": sheet["header_row"],
        "field_map": dict(proposal["field_map"]),
        "ignored": {h: "not mapped" for h in sheet["headers"] if h and h not in proposal["field_map"]},
        "date_format": proposal.get("date_format"),
        "sign_convention": proposal.get("sign_convention"),
        **({"tb_role": proposal.get("tb_role") or "closing"} if proposal["record_type"] == "trial_balance" else {}),
        "currency": currency,
        "confirmed": bool(auto),
        "source": proposal.get("source", "deterministic"),
        "confidence": dict(conf),
        "questions": list(proposal.get("needs", [])),
    }


# ------------------------------------------------------------------ validate

NEEDS_SIGN = {
    "journal_line": ("amount", {"positive_is_debit", "positive_is_credit"}),
    "trial_balance": ("closing", {"positive_is_debit", "positive_is_credit"}),
    "bank": ("amount", {"deposit_positive", "withdrawal_positive"}),
}


def validate_recipe(sheet: dict, recipe: dict) -> dict:
    rt = recipe.get("record_type")
    errors, warnings = [], []
    if rt not in RECORD_TYPES:
        return {"ok": False, "missing_required": [], "errors": [f"Unknown record type {rt}"], "warnings": [], "parse_rates": {}, "preview": []}
    if rt == "ignore":
        return {"ok": True, "missing_required": [], "errors": [], "warnings": ["Sheet excluded from processing; its rows are reported as excluded"], "parse_rates": {}, "preview": []}
    fmap = {k: v for k, v in recipe.get("field_map", {}).items() if v}
    headers = sheet["headers"]
    for col in fmap:
        if col not in headers:
            errors.append(f"Mapped column '{col}' does not exist in the sheet")
    for col, f in fmap.items():
        if f not in FIELDS[rt]:
            errors.append(f"'{f}' is not a field of {rt}")
    fields = list(fmap.values())
    dups = sorted({f for f in fields if fields.count(f) > 1})
    if dups:
        errors.append(f"Fields mapped more than once: {dups}")
    ok_req, missing = required_ok(rt, set(fields))
    inv = {v: k for k, v in fmap.items()}
    if rt in NEEDS_SIGN:
        fld, allowed = NEEDS_SIGN[rt]
        two_col = {"journal_line": ("debit", "credit"), "trial_balance": ("debit_balance", "credit_balance"), "bank": ("withdrawal", "deposit")}[rt]
        if fld in inv and not any(f in inv for f in two_col):
            if recipe.get("sign_convention") not in allowed:
                errors.append(f"Sign convention for '{inv[fld]}' must be confirmed ({' / '.join(sorted(allowed))}); LedgerLint does not infer it")
    date_fields = [f for f in fields if field_kind(rt, f) == "date"]
    if date_fields and not recipe.get("date_format"):
        errors.append("Date format must be selected")
    rates = {}
    for col, f in fmap.items():
        if col not in headers:
            continue
        vals = [v for v in column_values(sheet, headers.index(col), None) if str(v).strip()]
        if not vals:
            warnings.append(f"Column '{col}' is empty")
            continue
        kind = field_kind(rt, f)
        if kind == "date" and recipe.get("date_format"):
            r = sum(1 for v in vals if parse_date(v, recipe["date_format"]) is not None) / len(vals)
            rates[col] = round(r, 3)
        elif kind == "amount":
            okc = 0
            for v in vals:
                try:
                    parse_amount_cents(v)
                    okc += 1
                except AmountError:
                    pass
            rates[col] = round(okc / len(vals), 3)
        if col in rates and rates[col] < 1.0:
            warnings.append(f"{round((1 - rates[col]) * 100, 1)}% of '{col}' values do not parse; those rows become findings")
        if col in rates and rates[col] < 0.5:
            errors.append(f"Most values in '{col}' do not parse as {kind}; check the mapping")
    preview = []
    if not errors:
        recs, _ = normalize_sheet(sheet, recipe, limit=5)
        for kind, rid, rec, raw in recs:
            preview.append({"raw": raw, "normalized": {k: v for k, v in rec.items() if k not in ("src", "status", "status_reason", "issues")}})
    return {"ok": not errors and ok_req, "missing_required": missing, "errors": errors, "warnings": warnings, "parse_rates": rates, "preview": preview}


# ------------------------------------------------------------------ normalize

KIND_TO_STORE = {"account": "accounts", "journal_line": "lines", "trial_balance": "tb", "bank": "bank", "party": "parties", "bill": "bills"}


def _bool(v: str):
    s = str(v).strip().lower()
    if s in ("", "yes", "y", "true", "1", "active", "a"):
        return True
    if s in ("no", "n", "false", "0", "inactive", "i", "disabled"):
        return False
    return True


CURRENCY_MARK = re.compile(r"[$€£¥]|^\s*\(?\s*(CAD|USD|EUR|GBP|AUD)\b|\b(CAD|USD|EUR|GBP|AUD)\s*\)?\s*$", re.I)


def _amt(rec_issues, field, raw):
    try:
        v = parse_amount_cents(raw)
        if isinstance(raw, str) and v is not None and CURRENCY_MARK.search(raw) and not any(i["code"] == "CURRENCY_SYMBOL" for i in rec_issues):
            rec_issues.append({"field": field, "code": "CURRENCY_SYMBOL", "raw": raw})
        return v
    except AmountError as e:
        rec_issues.append({"field": field, "code": e.code, "raw": str(raw)})
        return None


def normalize_sheet(sheet: dict, recipe: dict, limit: int | None = None):
    """Returns (records, row_status) where records = [(store, rid, record, raw_row_dict)]."""
    rt = recipe["record_type"]
    out = []
    if rt == "ignore":
        return out, {}
    headers = sheet["headers"]
    fmap = {k: v for k, v in recipe.get("field_map", {}).items() if v and k in headers}
    col_of = {f: headers.index(c) for c, f in fmap.items()}
    df = recipe.get("date_format")
    sc = recipe.get("sign_convention")
    store = KIND_TO_STORE[rt]
    idx = data_row_indices(sheet, recipe.get("header_row"))
    if limit:
        idx = idx[:limit]
    for r in idx:
        row = sheet["rows"][r]
        get = lambda f: (row[col_of[f]] if f in col_of and col_of[f] < len(row) else None)  # noqa: E731
        raw = {c: row[headers.index(c)] for c in fmap}
        issues: list[dict] = []
        rec: dict = {"rid": f"{sheet['sheet_id']}:r{r}", "status": "active", "status_reason": "",
                     "src": [{"file_id": sheet["file_id"], "sheet_id": sheet["sheet_id"], "row": r}]}

        def date_field(f):
            v = get(f)
            if v is None or str(v).strip() == "":
                if f == "date":
                    issues.append({"field": f, "code": "MISSING", "raw": ""})
                return None
            d = parse_date(v, df) if df else None
            if d is None:
                issues.append({"field": f, "code": "INVALID_DATE", "raw": str(v)})
            return iso(d)

        if rt == "account":
            rec.update(account_id=get("account_id") or "", name=(get("name") or "").strip(),
                       category_raw=(get("category") or "").strip(), category=normalize_category(get("category")),
                       subtype=(get("subtype") or "").strip(), parent_id=(get("parent_id") or "").strip() or None,
                       active=_bool(get("active") or ""), normal_balance=_side(get("normal_balance")))
        elif rt == "journal_line":
            debit = credit = None
            if sc == "debit_credit_columns" or ("debit" in col_of or "credit" in col_of):
                debit = _amt(issues, "debit", get("debit"))
                credit = _amt(issues, "credit", get("credit"))
            elif "amount" in col_of:
                a = _amt(issues, "amount", get("amount"))
                if a is not None:
                    if sc == "positive_is_credit":
                        a = -a
                    debit, credit = (a, 0) if a >= 0 else (0, -a)
            rec.update(line_id=(get("line_id") or "").strip() or None, journal_id=(get("journal_id") or "").strip(),
                       date_raw=get("date") or "", date=date_field("date"), account_id=get("account_id") or "",
                       debit=debit or 0, credit=credit or 0,
                       description=get("description") or "", party=(get("party") or "").strip(),
                       currency=(get("currency") or recipe.get("currency") or "CAD").strip().upper(),
                       account_name=(get("account_name") or "").strip(), reference=(get("reference") or "").strip(),
                       source=(get("source") or "").strip(), entry_type=_entry_type(get("entry_type")))
            if debit is not None and credit is not None and debit and credit:
                issues.append({"field": "debit", "code": "BOTH_SIDES", "raw": f"{get('debit')} / {get('credit')}"})
            if (debit or 0) < 0 or (credit or 0) < 0:
                issues.append({"field": "debit" if (debit or 0) < 0 else "credit", "code": "NEGATIVE_DR_CR", "raw": str(get("debit") if (debit or 0) < 0 else get("credit"))})
        elif rt == "trial_balance":
            if "debit_balance" in col_of or "credit_balance" in col_of:
                d = _amt(issues, "debit_balance", get("debit_balance")) or 0
                c = _amt(issues, "credit_balance", get("credit_balance")) or 0
                closing = d - c
            else:
                closing = _amt(issues, "closing", get("closing"))
                if closing is not None and sc == "positive_is_credit":
                    closing = -closing
            opening = _amt(issues, "opening", get("opening")) if "opening" in col_of else None
            if opening is not None and sc == "positive_is_credit":
                opening = -opening
            if "debit_balance" in col_of and "credit_balance" in col_of and (_amt([], "d", get("debit_balance")) or 0) and (_amt([], "c", get("credit_balance")) or 0):
                issues.append({"field": "debit_balance", "code": "BOTH_SIDES", "raw": f"{get('debit_balance')} / {get('credit_balance')}"})
            rec.update(account_id=get("account_id") or "", account_name=(get("account_name") or "").strip(),
                       opening=opening, closing=closing, role=recipe.get("tb_role") or "closing")
        elif rt == "bank":
            if "withdrawal" in col_of or "deposit" in col_of:
                w = _amt(issues, "withdrawal", get("withdrawal")) or 0
                dp = _amt(issues, "deposit", get("deposit")) or 0
                amount = dp - abs(w)
            else:
                amount = _amt(issues, "amount", get("amount"))
                if amount is not None and sc == "withdrawal_positive":
                    amount = -amount
            rec.update(bank_txn_id=(get("bank_txn_id") or "").strip() or None, date=date_field("date"), amount=amount,
                       description=get("description") or "", reference=(get("reference") or "").strip())
        elif rt == "party":
            rec.update(party_id=(get("party_id") or "").strip(), name=(get("name") or "").strip(),
                       party_type=(get("party_type") or "").strip())
        elif rt == "bill":
            rec.update(doc_id=(get("doc_id") or "").strip(), party=(get("party") or "").strip(), date=date_field("date"),
                       due_date=date_field("due_date") if "due_date" in col_of else None,
                       total=_amt(issues, "total", get("total")), status_doc=(get("status_doc") or "").strip(),
                       description=get("description") or "")
        if issues:
            rec["issues"] = issues
        out.append((store, rec["rid"], rec, raw))
    return out, {}


def empty_snapshot() -> dict:
    return {"accounts": {}, "lines": {}, "tb": {}, "bank": {}, "parties": {}, "bills": {}}


def build_snapshot(files: list[dict], recipes: dict) -> dict:
    snap = empty_snapshot()
    for f in files:
        for sh in f["sheets"]:
            rec = recipes.get(sh["sheet_id"])
            if not rec or not rec.get("confirmed"):
                continue
            records, _ = normalize_sheet(sh, rec)
            for store, rid, r, _raw in records:
                snap[store][rid] = r
    return snap


def recipe_hash(recipe: dict) -> str:
    return short_hash({k: recipe.get(k) for k in ("record_type", "header_row", "field_map", "date_format", "sign_convention", "currency")})
