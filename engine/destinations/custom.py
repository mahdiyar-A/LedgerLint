"""Custom destination: parse a user template, propose a declarative recipe, apply it.

Recipes are data, never code: each output column uses one op from a fixed
allowlist. There is no eval and no free-form arithmetic; the only computed
amount is ``signed = debit - credit``.
"""
from __future__ import annotations

import csv
import io
import re

from engine.util import DATE_FORMATS, detect_date_formats, fmt_cents, parse_amount_cents, parse_date, sha256_hex, AmountError
from engine.destinations.package import active_records, add_lineage, formula_like_cells, natural_key, write_csv
from engine.destinations.qbo_ca import full_name, _accounts_by_id

LABEL = "template-validated, importer compatibility unverified"
BLANK_TEMPLATE_NOTE = ("Blank header-only template cannot establish mandatory fields or enum values; "
                       "mark required columns yourself.")

OPS = {"field", "constant", "date", "amount", "concat", "enum", "blank"}
LINE_FIELDS = ["rid", "journal_id", "line_id", "date", "account_id", "debit", "credit", "amount", "description", "party",
               "currency"]
DERIVED_FIELDS = ["account_name", "account_full_name"]
FIELDS = set(LINE_FIELDS) | set(DERIVED_FIELDS)
AMOUNT_FIELDS = {"debit", "credit", "signed", "amount"}  # amount == signed (debit - credit)
AMOUNT_SIGNS = {"as_is", "debit_positive", "credit_positive", "abs"}
COLUMN_KEYS = {"name", "op", "args", "required", "confidence", "confirmed", "sample"}

# normalized column name -> (op, args)
_ALIASES: list[tuple[tuple[str, ...], str, dict]] = [
    (("date", "txn date", "transaction date", "journal date", "posting date", "entry date", "gl date"), "date",
     {"field": "date"}),
    (("debit", "debits", "dr", "debit amount", "dr amount"), "amount", {"field": "debit"}),
    (("credit", "credits", "cr", "credit amount", "cr amount"), "amount", {"field": "credit"}),
    (("amount", "net amount", "signed amount", "value"), "amount", {"field": "amount", "sign": "as_is"}),
    (("account", "account name", "gl account", "account full name", "full account name"), "field",
     {"field": "account_full_name"}),
    (("account id", "account number", "account no", "acct", "acct no", "account code", "gl code"), "field",
     {"field": "account_id"}),
    (("account title", "short account name"), "field", {"field": "account_name"}),
    (("memo", "description", "narration", "details", "line description", "line memo"), "field",
     {"field": "description"}),
    (("entry", "journal", "journal no", "journal id", "journal number", "je", "entry no", "entry number",
      "journal no."), "field", {"field": "journal_id"}),
    (("line", "line no", "line id", "line number"), "field", {"field": "line_id"}),
    (("name", "party", "vendor", "customer", "payee", "contact"), "field", {"field": "party"}),
    (("currency", "ccy", "currency code"), "field", {"field": "currency"}),
]


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9/ ]+", " ", str(s or "").lower())).strip()


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(s or "").lower()).strip("_")[:40] or "destination"


# ---------------------------------------------------------------- template parsing

def _infer_kind(sample: str) -> str:
    s = (sample or "").strip()
    if not s:
        return "unknown"
    if detect_date_formats([s])["candidates"]:
        return "date"
    try:
        parse_amount_cents(s)
        return "amount"
    except AmountError:
        return "text"


def _columns_from_rows(rows: list[list]) -> tuple[list[dict], list[str]]:
    rows = [[("" if v is None else str(v)) for v in r] for r in rows]
    rows = [r for r in rows if any(c.strip() for c in r)]
    notes = []
    if not rows:
        return [], ["Template has no header row."]
    header = rows[0]
    while header and not header[-1].strip():  # trailing empty cells are not columns
        header = header[:-1]
    sample = rows[1] if len(rows) > 1 else []
    cols = []
    for i, name in enumerate(header):
        s = sample[i] if i < len(sample) else ""
        required = name.rstrip().endswith("*") or "(required)" in name.lower()
        cols.append({"name": name, "required": required, "sample": s, "inferred_kind": _infer_kind(s)})
        if not name.strip():
            notes.append(f"Column {i + 1} has an empty header.")
    seen = set()
    for c in cols:
        if c["name"] in seen:
            notes.append(f"Duplicate column header {c['name']!r}.")
        seen.add(c["name"])
    return cols, notes


def parse_template(filename: str, data: bytes) -> dict:
    """Parse a CSV/XLSX template: first non-empty row = headers, optional second row = samples."""
    if str(filename).lower().endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = wb.worksheets[0]
        rows = []
        for r in ws.iter_rows(values_only=True):
            rows.append(list(r))
            if sum(1 for x in rows if any(v not in (None, "") for v in x)) >= 2:
                break
        wb.close()
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252")
        rows = list(csv.reader(io.StringIO(text)))
    cols, notes = _columns_from_rows(rows)
    name = re.sub(r"\.(csv|xlsx|xlsm)$", "", str(filename), flags=re.I)
    return {"name": name, "columns": cols, "template_hash": sha256_hex(data), "notes": [BLANK_TEMPLATE_NOTE] + notes}


def parse_columns(names: list[str], name: str = "custom") -> dict:
    """Template defined by hand as a list of column names."""
    cols, notes = _columns_from_rows([list(names)])
    return {"name": name, "columns": cols, "template_hash": sha256_hex("\n".join(map(str, names))),
            "notes": [BLANK_TEMPLATE_NOTE] + notes}


# ---------------------------------------------------------------- recipe proposal

def _match(name: str) -> tuple[str, dict, float]:
    n = _norm(name).rstrip(" *").replace(" required", "").strip()
    for aliases, op, args in _ALIASES:
        if n in aliases:
            return op, dict(args), 0.95
    for aliases, op, args in _ALIASES:  # weaker: alias appears as whole words inside the name
        if any(len(a) > 2 and re.search(r"\b" + re.escape(a) + r"\b", n) for a in aliases):
            return op, dict(args), 0.6
    return "blank", {}, 0.0


def propose_recipe(columns, template_hash: str = "", name: str = "custom") -> dict:
    """Deterministic alias-based recipe proposal; unmatched columns become 'blank' (confidence 0)."""
    out = []
    for c in columns:
        c = {"name": c} if isinstance(c, str) else c
        op, args, conf = _match(c["name"])
        if op == "date":
            cands = detect_date_formats([c.get("sample")])["candidates"] if c.get("sample") else []
            args["format"] = cands[0] if len(cands) == 1 else "YYYY-MM-DD"
            if len(cands) != 1:
                conf = min(conf, 0.5)  # format must be confirmed
        out.append({"name": c["name"], "op": op, "args": args, "required": bool(c.get("required")),
                    "confidence": conf})
    return {"version": 1, "name": name, "template_hash": template_hash, "target_record": "journal_line",
            "columns": out}


# ---------------------------------------------------------------- recipe application

def validate_recipe(recipe: dict, template: dict | None = None) -> list[str]:
    """Structural checks; any error means nothing is generated."""
    errs = []
    if not isinstance(recipe, dict):
        return ["recipe must be an object"]
    if recipe.get("version") != 1:
        errs.append("recipe version must be 1")
    if recipe.get("target_record") != "journal_line":
        errs.append("target_record must be 'journal_line'")
    cols = recipe.get("columns")
    if not isinstance(cols, list) or not cols:
        return errs + ["recipe has no columns"]
    if template is not None:
        want = [c["name"] for c in template.get("columns", [])]
        got = [c.get("name") for c in cols]
        if got != want:
            errs.append(f"recipe columns {got} must equal template columns {want} in the same order")
        if template.get("template_hash") and recipe.get("template_hash") not in ("", None, template["template_hash"]):
            errs.append("recipe template_hash does not match the template")
    for c in cols:
        nm, op, args = c.get("name"), c.get("op"), c.get("args") or {}
        extra = set(c) - COLUMN_KEYS
        if extra:
            errs.append(f"column {nm!r}: unknown keys {sorted(extra)}")
        if op not in OPS:
            errs.append(f"column {nm!r}: op {op!r} is not allowed (allowed: {', '.join(sorted(OPS))})")
            continue
        if not isinstance(args, dict):
            errs.append(f"column {nm!r}: args must be an object")
            continue
        if op in ("field", "enum") and args.get("field") not in FIELDS:
            errs.append(f"column {nm!r}: unknown field {args.get('field')!r}")
        if op == "date":
            if args.get("field", "date") != "date":
                errs.append(f"column {nm!r}: date op only formats the 'date' field")
            if args.get("format") not in DATE_FORMATS:
                errs.append(f"column {nm!r}: unknown date format {args.get('format')!r}")
        if op == "amount" and args.get("field") not in AMOUNT_FIELDS:
            errs.append(f"column {nm!r}: amount field must be debit, credit or amount (signed)")
        if op == "amount" and args.get("sign", "as_is") not in AMOUNT_SIGNS:
            errs.append(f"column {nm!r}: amount sign must be one of {', '.join(sorted(AMOUNT_SIGNS))}")
        if op == "concat":
            fs = args.get("fields")
            if not isinstance(fs, list) or not fs or any(f not in FIELDS for f in fs):
                errs.append(f"column {nm!r}: concat fields must be a non-empty list of known fields")
            if not isinstance(args.get("sep", ""), str):
                errs.append(f"column {nm!r}: concat sep must be text")
        if op == "enum" and not isinstance(args.get("map"), dict):
            errs.append(f"column {nm!r}: enum map must be an object")
        if op == "constant":
            if not (c.get("confirmed") is True or args.get("confirmed") is True):
                errs.append(f"column {nm!r}: constant value must be confirmed by the user")
            if not isinstance(args.get("value"), str):
                errs.append(f"column {nm!r}: constant value must be text")
    return errs


def _field_value(rid, ln, field, accounts_by_id):
    if field == "rid":
        return rid
    if field == "account_name":
        return str((accounts_by_id.get(ln.get("account_id")) or {}).get("name") or "")
    if field == "account_full_name":
        return full_name(ln.get("account_id"), accounts_by_id)[0] or ""
    if field == "amount":
        return fmt_cents(int(ln.get("debit") or 0) - int(ln.get("credit") or 0))
    v = ln.get(field)
    if field in ("debit", "credit"):
        return fmt_cents(int(v or 0))
    return "" if v is None else str(v)


def _cell(rid, ln, col, accounts_by_id):
    """Returns (value, error|None)."""
    op, args = col["op"], col.get("args") or {}
    if op == "blank":
        return "", None
    if op == "constant":
        return args["value"], None
    if op == "field":
        return _field_value(rid, ln, args["field"], accounts_by_id), None
    if op == "date":
        d = parse_date(ln.get("date"), "YYYY-MM-DD") if ln.get("date") else None
        return (d.strftime(DATE_FORMATS[args["format"]]), None) if d else ("", None)
    if op == "amount":
        dr, cr = int(ln.get("debit") or 0), int(ln.get("credit") or 0)
        f, sign = args["field"], args.get("sign", "as_is")
        if f in ("signed", "amount"):
            v = dr - cr
            if sign == "credit_positive":
                v = -v
            elif sign == "abs":
                v = abs(v)
            return fmt_cents(v), None
        v = dr if f == "debit" else cr
        return ("" if v == 0 and args.get("blank_zero", True) else fmt_cents(v)), None
    if op == "concat":
        parts = [_field_value(rid, ln, f, accounts_by_id) for f in args["fields"]]
        return args.get("sep", " ").join(p for p in parts if p), None
    if op == "enum":
        raw = _field_value(rid, ln, args["field"], accounts_by_id)
        if raw in args["map"]:
            return str(args["map"][raw]), None
        if "default" in args:
            return str(args["default"]), None
        return "", f"value {raw!r} has no enum mapping"
    return "", f"op {op!r} not allowed"


def apply_recipe(snapshot: dict, recipe: dict, withheld_journals: dict | None = None,
                 template: dict | None = None) -> dict:
    """Render active, non-withheld journal lines through the recipe into import/custom_<slug>.csv."""
    errors = validate_recipe(recipe, template)
    result = {"label": LABEL, "files": [], "lineage": {}, "preview": [], "errors": errors, "warnings": [],
              "row_count": 0}
    if errors:
        return result

    cols = recipe["columns"]
    header = [c["name"] for c in cols]
    path = f"import/custom_{_slug(recipe.get('name') or (template or {}).get('name'))}.csv"
    by_id, _, _ = _accounts_by_id(snapshot)
    withheld = {str(j) for j in (withheld_journals or {})}
    lines = [x for x in active_records(snapshot, "lines") if str(x[1].get("journal_id") or "") not in withheld]
    lines.sort(key=lambda x: (natural_key(x[1].get("journal_id")), natural_key(x[1].get("line_id")),
                              natural_key(x[0])))

    rows, lineage = [], {}
    for i, (rid, ln) in enumerate(lines, start=1):
        row = []
        for c in cols:
            v, err = _cell(rid, ln, c, by_id)
            if err:
                errors.append(f"row {i} ({rid}) column {c['name']!r}: {err}")
            if c.get("required") and not str(v).strip():
                errors.append(f"row {i} ({rid}) column {c['name']!r}: required value is empty")
            row.append(v)
        rows.append(row)
        add_lineage(lineage, rid, path, i)

    cells = formula_like_cells(path, header, rows)
    if cells:
        result["warnings"].append("import cells start with = + - @ (left unchanged): " + "; ".join(cells[:20]))
    if withheld:
        result["warnings"].append(f"{len(withheld)} journal(s) withheld from this output")
    if any(c["op"] == "blank" for c in cols):
        result["warnings"].append("columns left blank: " + ", ".join(c["name"] for c in cols if c["op"] == "blank"))
    result.update(files=[{"path": path, "content": write_csv(rows, header), "kind": "import"}], lineage=lineage,
                  preview=[dict(zip(header, r)) for r in rows[:10]], row_count=len(rows))
    return result
