"""LedgerLint HTTP API (FastAPI). Deployed as a Vercel Python function; also
runs locally with `uvicorn api.index:app`.

Stateless: every request carries the signed session token, every response
returns the new token plus the full view. Nothing is stored server-side.
"""
from __future__ import annotations

import json
import logging
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from fastapi import FastAPI, File, Form, Request, UploadFile  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse  # noqa: E402

from engine import session as S  # noqa: E402
from engine.agents.provider import ai_status  # noqa: E402
from engine.intake import MAX_FILE_BYTES, IntakeError  # noqa: E402
from engine.policy import PolicyError  # noqa: E402
from engine.seal import TokenError, seal, signing_mode, unseal  # noqa: E402

log = logging.getLogger("ledgerlint")
app = FastAPI(title="LedgerLint API", version="1.0", docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
DEMO_DIR = os.path.join(ROOT, "fixtures", "demo")


class ApiError(Exception):
    def __init__(self, code, message, status=400, extra=None):
        super().__init__(message)
        self.code, self.status, self.extra = code, status, extra or {}


def _err(status, code, message, extra=None):
    return JSONResponse(status_code=status, content={"detail": {"code": code, "message": message, **(extra or {})}})


@app.exception_handler(ApiError)
async def _api_err(_, e: ApiError):
    return _err(e.status, e.code, str(e), e.extra)


@app.exception_handler(S.SessionError)
async def _sess_err(_, e: S.SessionError):
    return _err(e.status, e.code, str(e), e.extra)


@app.exception_handler(PolicyError)
async def _pol_err(_, e: PolicyError):
    return _err(getattr(e, "status", 403), e.code, str(e))


@app.exception_handler(TokenError)
async def _tok_err(_, e: TokenError):
    return _err(e.status, e.code, str(e))


@app.exception_handler(IntakeError)
async def _intake_err(_, e: IntakeError):
    return _err(422, e.code, str(e))


@app.exception_handler(Exception)
async def _unexpected(_, e: Exception):
    log.exception("unhandled error")
    return _err(500, "INTERNAL_ERROR", f"Unexpected server error ({type(e).__name__}). No records were changed.")


# ------------------------------------------------------------------ helpers

async def _body(req: Request) -> dict:
    try:
        b = await req.json()
    except Exception:
        raise ApiError("BAD_REQUEST", "request body must be JSON", 400)
    if not isinstance(b, dict):
        raise ApiError("BAD_REQUEST", "request body must be a JSON object", 400)
    return b


def _str(b, k, required=True, maxlen=200):
    v = b.get(k)
    if v is None or v == "":
        if required:
            raise ApiError("BAD_REQUEST", f"missing field {k}", 422)
        return None
    if not isinstance(v, str):
        raise ApiError("BAD_REQUEST", f"{k} must be text", 422)
    return v[:maxlen]


def _ids(b, k):
    v = b.get(k)
    if v is None:
        return None
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise ApiError("BAD_REQUEST", f"{k} must be a list of ids", 422)
    return v[:500]


def _out(state, **extra):
    return {"token": seal(state), "view": S.view(state), **extra}


def _state(token):
    return unseal(token)


# ------------------------------------------------------------------ routes

@app.get("/api/health")
def health():
    ai = ai_status()
    return {"ok": True, "ai": {"available": ai["available"], "provider": ",".join(sorted(set(ai.get("providers", {}).values()))) if ai["available"] else "none",
                               "models": ai["models"]}, "signing": signing_mode()}


@app.post("/api/session/new")
def session_new():
    st = S.new_state()
    S.audit(st, "human", "session", "new session")
    return _out(st)


@app.post("/api/session/demo")
def session_demo():
    st = S.new_state(demo=True)
    S.load_demo(st, DEMO_DIR)
    return _out(st)


@app.post("/api/view")
async def view(req: Request):
    b = await _body(req)
    st = _state(_str(b, "token", maxlen=10**8))
    return _out(st)


@app.post("/api/files")
async def files(token: str = Form(...), files: list[UploadFile] = File(...)):
    st = _state(token)
    uploads = []
    for f in files[: S.MAX_FILES + 1]:
        data = await f.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise ApiError("FILE_TOO_LARGE", f"{f.filename}: larger than {MAX_FILE_BYTES // 1_000_000} MB", 413)
        uploads.append((os.path.basename(f.filename or "upload.csv")[:120], data))
    S.add_files(st, uploads)
    return _out(st)


@app.post("/api/files/remove")
async def files_remove(req: Request):
    b = await _body(req)
    st = _state(_str(b, "token", maxlen=10**8))
    S.remove_file(st, _str(b, "file_id"))
    return _out(st)


@app.post("/api/settings")
async def settings(req: Request):
    b = await _body(req)
    st = _state(_str(b, "token", maxlen=10**8))
    s = b.get("settings")
    if not isinstance(s, dict):
        raise ApiError("BAD_REQUEST", "settings must be an object", 422)
    S.update_settings(st, s)
    return _out(st)


@app.post("/api/mapping/propose")
async def mapping_propose(req: Request):
    b = await _body(req)
    st = _state(_str(b, "token", maxlen=10**8))
    S.propose(st, _ids(b, "sheet_ids"))
    return _out(st)


@app.post("/api/mapping/update")
async def mapping_update(req: Request):
    b = await _body(req)
    st = _state(_str(b, "token", maxlen=10**8))
    r = b.get("recipe")
    if not isinstance(r, dict):
        raise ApiError("BAD_REQUEST", "recipe must be an object", 422)
    S.update_recipe(st, _str(b, "sheet_id"), r)
    return _out(st)


@app.post("/api/mapping/commit")
async def mapping_commit(req: Request):
    b = await _body(req)
    st = _state(_str(b, "token", maxlen=10**8))
    S.commit(st)
    return _out(st)


@app.post("/api/investigate")
async def investigate(req: Request):
    b = await _body(req)
    st = _state(_str(b, "token", maxlen=10**8))
    n = S.investigate(st, _ids(b, "finding_ids"))
    return _out(st, investigated=n)


@app.post("/api/proposals/create")
async def proposals_create(req: Request):
    b = await _body(req)
    st = _state(_str(b, "token", maxlen=10**8))
    params = b.get("params")
    if params is not None and not isinstance(params, dict):
        raise ApiError("BAD_REQUEST", "params must be an object", 422)
    pid = S.create_proposal(st, _str(b, "finding_id"), _str(b, "option_id"), params)
    prop = st["proposals"].get(pid) if pid else None
    if prop and prop["status"] == "blocked":
        # Persist the refusal in the audit trail (new token) and report it as a policy block.
        tok = seal(st)
        return JSONResponse(status_code=403, content={"detail": {"code": "BLOCKED_BY_POLICY", "proposal_id": pid,
                                                                 "message": f"{prop['label']}: refused by policy, even with approval. {prop['policy']['reasons'][-1]}"},
                                                      "token": tok, "view": S.view(st)})
    return _out(st, proposal_id=pid)


@app.post("/api/proposals/approve")
async def proposals_approve(req: Request):
    b = await _body(req)
    st = _state(_str(b, "token", maxlen=10**8))
    try:
        cid = S.approve(st, _str(b, "proposal_id"), _str(b, "note", False, 500) or "", _str(b, "override_reason", False, 500) or "")
    except S.SessionError as e:
        if e.code in ("BLOCKED_BY_POLICY", "STALE_APPROVAL"):
            # the refusal itself is recorded as a decision; return the updated token alongside the error
            return JSONResponse(status_code=e.status, content={"detail": {"code": e.code, "message": str(e)}, "token": seal(st), "view": S.view(st)})
        raise
    return _out(st, change_id=cid)


@app.post("/api/proposals/reject")
async def proposals_reject(req: Request):
    b = await _body(req)
    st = _state(_str(b, "token", maxlen=10**8))
    S.reject(st, _str(b, "proposal_id"), _str(b, "note", False, 500) or "")
    return _out(st)


@app.post("/api/findings/defer")
async def findings_defer(req: Request):
    b = await _body(req)
    st = _state(_str(b, "token", maxlen=10**8))
    S.defer(st, _str(b, "finding_id"), _str(b, "note", False, 500) or "Deferred by reviewer")
    return _out(st)


@app.post("/api/changes/undo")
async def changes_undo(req: Request):
    b = await _body(req)
    st = _state(_str(b, "token", maxlen=10**8))
    cid = S.undo(st, _str(b, "change_id"))
    return _out(st, change_id=cid)


@app.post("/api/destination/qbo")
async def destination_qbo(req: Request):
    b = await _body(req)
    st = _state(_str(b, "token", maxlen=10**8))
    ov = b.get("account_overrides")
    if ov is not None and not isinstance(ov, dict):
        raise ApiError("BAD_REQUEST", "account_overrides must be an object", 422)
    S.update_qbo(st, _str(b, "date_format", False), ov)
    return _out(st)


@app.post("/api/destination/custom/template")
async def destination_custom_template(token: str = Form(...), name: str = Form(""), file: UploadFile | None = File(None), columns: str | None = Form(None)):
    st = _state(token)
    data = fname = cols = None
    if file is not None:
        data = await file.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise ApiError("FILE_TOO_LARGE", "template larger than 4 MB", 413)
        fname = file.filename
    elif columns:
        try:
            cols = json.loads(columns)
        except Exception:
            cols = [c.strip() for c in columns.split(",") if c.strip()]
        if not isinstance(cols, list):
            raise ApiError("BAD_REQUEST", "columns must be a JSON list of names", 422)
    S.set_custom_template(st, name[:60], data, fname, cols)
    return _out(st)


@app.post("/api/destination/custom/recipe")
async def destination_custom_recipe(req: Request):
    b = await _body(req)
    st = _state(_str(b, "token", maxlen=10**8))
    res = S.set_custom_recipe(st, b.get("recipe"))
    return _out(st, preview=res["preview"], preview_errors=res["errors"], preview_warnings=res["warnings"])


@app.post("/api/export")
async def export(req: Request):
    b = await _body(req)
    st = _state(_str(b, "token", maxlen=10**8))
    try:
        res = S.export(st, _str(b, "target"), _str(b, "mode"))
    except S.SessionError as e:
        if e.code == "EXPORT_BLOCKED":
            return JSONResponse(status_code=e.status, content={"detail": {"code": e.code, "message": str(e), **e.extra}, "token": seal(st), "view": S.view(st)})
        raise
    return _out(st, **res)


@app.post("/api/lineage")
async def lineage(req: Request):
    b = await _body(req)
    st = _state(_str(b, "token", maxlen=10**8))
    return {"lineage": S.lineage(st, _str(b, "rid"))}


@app.post("/api/rules")
def rules():
    from engine.rules import catalog
    return {"rules": catalog()}


# ------------------------------------------------------------------ local single-process mode: serve the built UI

DIST = os.path.join(ROOT, "web", "dist")
if os.path.isdir(DIST) and not os.environ.get("VERCEL"):
    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            return _err(404, "NOT_FOUND", "no such API route")
        fp = os.path.normpath(os.path.join(DIST, path))
        if path and fp.startswith(DIST) and os.path.isfile(fp):
            return FileResponse(fp)
        return FileResponse(os.path.join(DIST, "index.html"))
