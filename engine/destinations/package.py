"""Shared output helpers: CSV writing, report-cell sanitization, deterministic ZIP.

Import files (``import/...``) are written exactly as a destination importer
should read them. Report files (``reports/...``) are for humans opening them in
a spreadsheet, so their text cells are protected against formula injection.
"""
from __future__ import annotations

import csv
import io
import json
import re
import zipfile

from engine.util import sha256_hex

FORMULA_PREFIXES = ("=", "+", "-", "@")
ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)  # fixed timestamp => byte-identical archives
ALLOWED_PREFIXES = ("import/", "reports/")


# ---------------------------------------------------------------- CSV

def sanitize_report_cell(s):
    """Prefix a single quote to text cells a spreadsheet would treat as a formula.

    Also covers leading tab/CR, which some spreadsheets strip before evaluating.
    Non-string values pass through unchanged.
    """
    if not isinstance(s, str) or not s:
        return s
    if s[0] in FORMULA_PREFIXES or s[0] in ("\t", "\r"):
        return "'" + s
    return s


def write_csv(rows, header, report: bool = False) -> str:
    """Render rows (lists or dicts keyed by header) as RFC-4180-ish CSV text.

    utf-8 text, QUOTE_MINIMAL, ``\\r\\n`` line endings. ``report=True`` sanitizes
    every cell (header included) against formula injection.
    """
    buf = io.StringIO()
    w = csv.writer(buf, quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
    clean = sanitize_report_cell if report else (lambda v: v)
    w.writerow([clean("" if h is None else str(h)) for h in header])
    for r in rows:
        vals = [r.get(h, "") for h in header] if isinstance(r, dict) else list(r)
        w.writerow([clean("" if v is None else (v if isinstance(v, str) else str(v))) for v in vals])
    return buf.getvalue()


def formula_like_cells(path: str, header, rows) -> list[str]:
    """List cells in an import file that start with a formula prefix.

    Import data is never mutated; callers surface these as warnings instead.
    """
    out = []
    for i, r in enumerate(rows, start=1):
        vals = [r.get(h, "") for h in header] if isinstance(r, dict) else list(r)
        for h, v in zip(header, vals):
            if isinstance(v, str) and v and v[0] in FORMULA_PREFIXES:
                out.append(f"{path} row {i} column '{h}': {v[:40]!r}")
    return out


def count_csv_rows(text: str) -> int:
    """Data rows in CSV text (header excluded)."""
    n = sum(1 for _ in csv.reader(io.StringIO(text)))
    return max(n - 1, 0)


# ---------------------------------------------------------------- records

_NUM = re.compile(r"(\d+)")


def natural_key(s) -> tuple:
    """Sort key that orders 'GL:r2' before 'GL:r10'."""
    return tuple(int(p) if p.isdigit() else p for p in _NUM.split(str(s or "")))


def active_records(snapshot: dict, kind: str) -> list[tuple[str, dict]]:
    """(rid, record) pairs with status == 'active', in natural rid order."""
    recs = (snapshot or {}).get(kind) or {}
    return sorted(((rid, r) for rid, r in recs.items() if r.get("status") == "active"),
                  key=lambda x: natural_key(x[0]))


def src_cells(rec: dict) -> tuple[str, str]:
    """(source_file, source_row) strings from a record's ``src`` list."""
    src = rec.get("src") or []
    files = "|".join(str(s.get("file_id", "")) + (f"/{s['sheet_id']}" if s.get("sheet_id") else "") for s in src)
    rows = "|".join(str(s.get("row", "")) for s in src)
    return files, rows


def add_lineage(lineage: dict, rid: str, path: str, row: int) -> None:
    lineage.setdefault(rid, []).append({"file": path, "row": row})


# ---------------------------------------------------------------- ZIP

def _check_path(path: str) -> None:
    if not path.startswith(ALLOWED_PREFIXES) or ".." in path.split("/") or path.startswith("/"):
        raise ValueError(f"package path must live under import/ or reports/: {path!r}")


def _as_bytes(content) -> bytes:
    if isinstance(content, bytes):
        return content
    if isinstance(content, str):
        return content.encode("utf-8")
    return json.dumps(content, indent=2, sort_keys=True, default=str).encode("utf-8")


def build_manifest(files: list[dict], manifest: dict | None = None) -> dict:
    """Manifest = caller metadata + per-file sha256, size, kind and CSV row count."""
    entries = []
    for f in sorted(files, key=lambda f: f["path"]):
        _check_path(f["path"])
        data = _as_bytes(f["content"])
        kind = "import" if f["path"].startswith("import/") else "report"
        rows = count_csv_rows(data.decode("utf-8")) if f["path"].lower().endswith(".csv") else None
        entries.append({"path": f["path"], "kind": kind, "sha256": sha256_hex(data), "bytes": len(data), "rows": rows})
    m = dict(manifest or {})
    m["manifest_version"] = 1
    m["files"] = entries
    m["note"] = m.get("note") or ("Files under import/ are importer inputs. Files under reports/ are for review only "
                                  "and must not be imported.")
    return m


def build_zip(files: list[dict], manifest: dict | None = None) -> bytes:
    """Deterministic ZIP: manifest.json at root, then files sorted by path, fixed timestamps."""
    m = build_manifest(files, manifest)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
        def put(name: str, data: bytes):
            zi = zipfile.ZipInfo(name, date_time=ZIP_EPOCH)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.create_system = 3
            zi.external_attr = 0o644 << 16
            z.writestr(zi, data)
        put("manifest.json", json.dumps(m, indent=2, sort_keys=True, default=str).encode("utf-8"))
        for f in sorted(files, key=lambda f: f["path"]):
            put(f["path"], _as_bytes(f["content"]))
    return buf.getvalue()
