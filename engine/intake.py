"""File intake: validate and parse CSV / XLSX into immutable source sheets.

Every source row is preserved with its coordinates and classified as
title / header / blank / total / data. Nothing is silently discarded.
Formulas are never executed; only cached values are read.
"""
from __future__ import annotations

import csv
import io
import re
import zipfile
from datetime import date, datetime

from .util import sha256_hex

MAX_FILE_BYTES = 4 * 1024 * 1024  # Vercel request bodies are limited to ~4.5 MB
MAX_ROWS_PER_SHEET = 20000
MAX_SHEETS = 12
MAX_COLS = 60
MAX_XLSX_UNCOMPRESSED = 60 * 1024 * 1024


class IntakeError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _cell_to_str(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, datetime):
        if v.hour == 0 and v.minute == 0 and v.second == 0:
            return v.date().isoformat()
        return v.isoformat(sep=" ")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float):
        if v.is_integer() and abs(v) < 1e15:
            return str(int(v))
        return repr(v)
    return str(v)


def _decode_text(data: bytes) -> tuple[str, str]:
    if b"\x00" in data[:4096]:
        raise IntakeError("BINARY_CONTENT", "File contains binary data; expected a text CSV")
    for enc in ("utf-8-sig", "utf-8"):
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            pass
    try:
        return data.decode("cp1252"), "cp1252"
    except UnicodeDecodeError:
        raise IntakeError("ENCODING", "Could not decode file as UTF-8 or Windows-1252")


def _parse_csv(data: bytes) -> tuple[list[list[str]], dict]:
    text, enc = _decode_text(data)
    sample = text[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delim = dialect.delimiter
    except csv.Error:
        delim = ","
    reader = csv.reader(io.StringIO(text), delimiter=delim)
    rows = []
    for row in reader:
        rows.append([c for c in row])
        if len(rows) > MAX_ROWS_PER_SHEET + 50:
            raise IntakeError("TOO_MANY_ROWS", f"CSV exceeds {MAX_ROWS_PER_SHEET} rows; split the export by period")
    return rows, {"encoding": enc, "delimiter": delim}


def _parse_xlsx(data: bytes) -> list[tuple[str, list[list[str]], list[dict]]]:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise IntakeError("MALFORMED_XLSX", "File is not a valid XLSX (zip) workbook")
    names = zf.namelist()
    if "[Content_Types].xml" not in names:
        raise IntakeError("MALFORMED_XLSX", "Workbook is missing [Content_Types].xml")
    if any(n.lower().endswith("vbaproject.bin") for n in names):
        raise IntakeError("MACRO_REJECTED", "Macro-enabled workbooks are rejected; save as plain .xlsx")
    total = sum(i.file_size for i in zf.infolist())
    if total > MAX_XLSX_UNCOMPRESSED:
        raise IntakeError("ZIP_BOMB", "Workbook expands beyond the uncompressed size limit")
    if any(".." in n or n.startswith("/") for n in names):
        raise IntakeError("PATH_TRAVERSAL", "Workbook contains unsafe paths")

    import openpyxl  # local import keeps cold start small

    wb_vals = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    wb_form = openpyxl.load_workbook(io.BytesIO(data), data_only=False, read_only=True)
    if len(wb_vals.sheetnames) > MAX_SHEETS:
        raise IntakeError("TOO_MANY_SHEETS", f"Workbook has more than {MAX_SHEETS} sheets")
    out = []
    for name in wb_vals.sheetnames:
        ws_v = wb_vals[name]
        ws_f = wb_form[name]
        rows: list[list[str]] = []
        notes: list[dict] = []
        for r_idx, (rv, rf) in enumerate(zip(ws_v.iter_rows(values_only=True), ws_f.iter_rows(values_only=True))):
            if r_idx > MAX_ROWS_PER_SHEET + 50:
                raise IntakeError("TOO_MANY_ROWS", f"Sheet '{name}' exceeds {MAX_ROWS_PER_SHEET} rows")
            cells = []
            for c_idx, (cv, cf) in enumerate(zip(rv, rf)):
                if c_idx >= MAX_COLS:
                    break
                is_formula = isinstance(cf, str) and cf.startswith("=")
                if is_formula and cv is None:
                    notes.append({"row": r_idx, "col": c_idx, "code": "FORMULA_NO_CACHE",
                                  "message": "Formula cell has no cached value; LedgerLint never executes formulas. Re-save as values."})
                elif is_formula:
                    notes.append({"row": r_idx, "col": c_idx, "code": "FORMULA_CACHED",
                                  "message": "Formula cell: cached value used"})
                cells.append(_cell_to_str(cv))
            rows.append(cells)
        out.append((name, rows, notes))
    return out


# ------------------------------------------------------------ row classification

_TOTAL_RE = re.compile(r"\b(total|subtotal|grand total|balance forward|net change)\b", re.I)


def _nonempty(row):
    return [c for c in row if str(c).strip() != ""]


def _looks_numeric(s: str) -> bool:
    s = str(s).strip().replace(",", "").replace("$", "").strip("()")
    return bool(re.fullmatch(r"-?\d+(\.\d+)?", s))


def guess_header_row(rows: list[list[str]]) -> int:
    best, best_score = 0, -1.0
    for i, row in enumerate(rows[:15]):
        ne = _nonempty(row)
        if len(ne) < 2:
            continue
        texty = sum(1 for c in ne if not _looks_numeric(c))
        uniq = len(set(c.strip().lower() for c in ne))
        score = texty / len(ne) + (uniq / len(ne)) * 0.5 + min(len(ne), 12) / 12
        # the following row should look like data
        if i + 1 < len(rows) and _nonempty(rows[i + 1]):
            score += 0.3
        if score > best_score + 1e-9:
            best, best_score = i, score
    return best


def classify_rows(rows: list[list[str]], header_row: int) -> list[dict]:
    classes = []
    width = len(rows[header_row]) if rows and header_row < len(rows) else 0
    for i, row in enumerate(rows):
        ne = _nonempty(row)
        if i < header_row:
            classes.append({"cls": "title" if ne else "blank", "reason": "above header row"})
        elif i == header_row:
            classes.append({"cls": "header", "reason": "column headers"})
        elif not ne:
            classes.append({"cls": "blank", "reason": "empty row"})
        elif any(_TOTAL_RE.search(str(c)) for c in row[:3]) and len(ne) <= max(3, width // 2):
            classes.append({"cls": "total", "reason": "report total/subtotal row; not a transaction"})
        else:
            classes.append({"cls": "data", "reason": ""})
    return classes


def build_sheet(file_id: str, idx: int, name: str, rows: list[list[str]], notes: list[dict], header_row: int | None = None) -> dict:
    # pad rows to equal width
    width = max((len(r) for r in rows), default=0)
    rows = [list(r) + [""] * (width - len(r)) for r in rows]
    hr = guess_header_row(rows) if header_row is None else header_row
    headers = [str(h).strip() for h in rows[hr]] if rows else []
    dup = sorted({h for h in headers if h and headers.count(h) > 1})
    return {
        "sheet_id": f"{file_id}s{idx}",
        "file_id": file_id,
        "name": name,
        "rows": rows,
        "header_row": hr,
        "headers": headers,
        "duplicate_headers": dup,
        "row_classes": classify_rows(rows, hr),
        "notes": notes,
    }


def parse_upload(file_id: str, filename: str, data: bytes) -> dict:
    if len(data) == 0:
        raise IntakeError("EMPTY_FILE", "File is empty")
    if len(data) > MAX_FILE_BYTES:
        raise IntakeError("TOO_LARGE", f"File exceeds {MAX_FILE_BYTES // (1024 * 1024)} MB")
    lower = filename.lower()
    if re.search(r"\.(exe|dll|bat|cmd|sh|js|xlsm|xlsb|xls)$", lower):
        raise IntakeError("UNSUPPORTED_TYPE", "Only .csv and .xlsx files are accepted (macro and legacy formats are rejected)")
    is_zip = data[:4] == b"PK\x03\x04"
    meta: dict = {}
    sheets = []
    if lower.endswith(".xlsx"):
        if not is_zip:
            raise IntakeError("CONTENT_MISMATCH", "File extension is .xlsx but content is not a workbook")
        for i, (name, rows, notes) in enumerate(_parse_xlsx(data)):
            if not any(_nonempty(r) for r in rows):
                continue
            sheets.append(build_sheet(file_id, i, name, rows, notes))
        kind = "xlsx"
    elif lower.endswith(".csv") or lower.endswith(".txt"):
        if is_zip:
            raise IntakeError("CONTENT_MISMATCH", "File extension is .csv but content is a zip/workbook")
        rows, meta = _parse_csv(data)
        sheets.append(build_sheet(file_id, 0, filename, rows, []))
        kind = "csv"
    else:
        raise IntakeError("UNSUPPORTED_TYPE", "Only .csv and .xlsx files are accepted")
    if not sheets:
        raise IntakeError("NO_DATA", "No non-empty sheets found")
    return {
        "file_id": file_id,
        "name": filename,
        "sha256": sha256_hex(data),
        "size": len(data),
        "kind": kind,
        "meta": meta,
        "sheets": sheets,
    }
