"""Low-level helpers: exact money parsing, date parsing, hashing.

Money is always handled as integer minor units (cents). Binary floats are never
used for ledger arithmetic.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

# ---------------------------------------------------------------- hashing

def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def sha256_hex(data: bytes | str) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def short_hash(obj, n: int = 12) -> str:
    return sha256_hex(canonical_json(obj))[:n]


# ---------------------------------------------------------------- money

_CURRENCY_RE = re.compile(r"^(CAD|USD|C\$|CA\$|US\$|\$)\s*|\s*(CAD|USD)$", re.I)
EU_STYLE = re.compile(r"^-?\d{1,3}(\.\d{3})+,\d{1,2}$")  # 1.234,56
PLAIN_COMMA_DECIMAL = re.compile(r"^-?\d+,\d{1,2}$")  # 1234,56


class AmountError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def parse_amount_cents(raw) -> int | None:
    """Parse an en-CA formatted amount into integer cents.

    Returns None for blank. Raises AmountError for anything that is not an
    unambiguous finite amount with at most 2 decimal places.
    """
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise AmountError("NONNUMERIC", f"boolean is not an amount: {raw}")
    if isinstance(raw, int):
        return raw * 100
    if isinstance(raw, float):
        # XLSX numeric cells arrive as float; convert via repr to keep the
        # displayed decimal, then validate precision like any string.
        raw = repr(raw)
    s = str(raw).strip()
    if s == "" or s in {"-", "—"}:
        return None
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg = True
        s = s[1:-1].strip()
    if s.endswith("-") and not s.startswith("-"):
        neg = True
        s = s[:-1].strip()
    s = _CURRENCY_RE.sub("", s).strip()
    if s.startswith("-"):
        neg = not neg
        s = s[1:].strip()
    s = _CURRENCY_RE.sub("", s).strip()
    if EU_STYLE.match(s) or PLAIN_COMMA_DECIMAL.match(s):
        raise AmountError("DECIMAL_AMBIGUOUS", f"'{raw}' uses a comma decimal separator; locale must be confirmed")
    s = s.replace(",", "").replace(" ", "")
    if not re.fullmatch(r"\d+(\.\d+)?|\.\d+", s):
        raise AmountError("NONNUMERIC", f"'{raw}' is not a number")
    try:
        d = Decimal(s)
    except InvalidOperation:
        raise AmountError("NONNUMERIC", f"'{raw}' is not a number")
    if not d.is_finite():
        raise AmountError("NONNUMERIC", f"'{raw}' is not finite")
    if d.as_tuple().exponent < -2:
        # e.g. 10.005 — never round silently
        q = d.quantize(Decimal("0.01"))
        if q != d:
            raise AmountError("EXCESS_PRECISION", f"'{raw}' has more than 2 decimal places; rounding requires an explicit policy")
        d = q
    cents = int((d * 100).to_integral_value())
    return -cents if neg else cents


def fmt_cents(c: int | None, thousands: bool = False) -> str:
    if c is None:
        return ""
    sign = "-" if c < 0 else ""
    c = abs(c)
    whole, frac = divmod(c, 100)
    w = f"{whole:,}" if thousands else str(whole)
    return f"{sign}{w}.{frac:02d}"


# ---------------------------------------------------------------- dates

DATE_FORMATS = {
    "YYYY-MM-DD": "%Y-%m-%d",
    "YYYY/MM/DD": "%Y/%m/%d",
    "DD/MM/YYYY": "%d/%m/%Y",
    "MM/DD/YYYY": "%m/%d/%Y",
    "DD-MM-YYYY": "%d-%m-%Y",
    "MM-DD-YYYY": "%m-%d-%Y",
    "DD-MMM-YYYY": "%d-%b-%Y",
    "MMM DD, YYYY": "%b %d, %Y",
    "YYYYMMDD": "%Y%m%d",
}


def _excel_serial(v: float) -> date | None:
    if 20000 < v < 80000:
        return date(1899, 12, 30) + timedelta(days=int(v))
    return None


def parse_date(raw, fmt_key: str) -> date | None:
    """Parse one value with one declared format. Returns None if it does not parse."""
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    s = str(raw).strip()
    if not s:
        return None
    # ISO timestamps from XLSX conversion: "2026-01-05 00:00:00"
    if fmt_key == "YYYY-MM-DD" and re.fullmatch(r"\d{4}-\d{2}-\d{2}[ T]00:00:00", s):
        s = s[:10]
    pattern = DATE_FORMATS.get(fmt_key)
    if not pattern:
        return None
    try:
        return datetime.strptime(s, pattern).date()
    except ValueError:
        return None


def detect_date_formats(values: list) -> dict:
    """Return {"candidates": [...], "parse_rate": {fmt: rate}, "ambiguous": bool}.

    A format is a candidate when it parses >= 90% of non-blank values. If more
    than one candidate remains (e.g. all days <= 12), the result is ambiguous
    and the user must confirm — LedgerLint never guesses date locale.
    """
    vals = [v for v in values if v is not None and str(v).strip() != ""]
    if not vals:
        return {"candidates": [], "parse_rate": {}, "ambiguous": False, "native": False}
    if all(isinstance(v, (date, datetime)) for v in vals):
        return {"candidates": ["NATIVE"], "parse_rate": {"NATIVE": 1.0}, "ambiguous": False, "native": True}
    rates = {}
    for k in DATE_FORMATS:
        ok = sum(1 for v in vals if parse_date(v, k) is not None)
        rates[k] = ok / len(vals)
    cands = [k for k, r in rates.items() if r >= 0.9]
    return {"candidates": cands, "parse_rate": rates, "ambiguous": len(cands) > 1, "native": False}


def iso(d: date | None) -> str | None:
    return d.isoformat() if d else None
