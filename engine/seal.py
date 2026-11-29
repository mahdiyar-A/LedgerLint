"""Stateless session tokens. The whole session (files, recipes, snapshots,
decisions, audit) travels in an opaque, HMAC-signed, compressed token; the
server keeps nothing between requests.

token = base64url(zlib(json)) + "." + base64url(hmac_sha256(secret, payload))

A tampered, truncated or foreign-secret token is rejected (403 BAD_TOKEN).
Tokens expire after TOKEN_TTL_S. The token is not encrypted: it is signed so
the server can trust its own state, and it lives only in the user's browser.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import hmac
import json
import os
import time
import zlib

DEV_SECRET = "ledgerlint-dev-secret-not-for-production"
TOKEN_TTL_S = 24 * 3600
MAX_TOKEN_BYTES = 3_500_000  # keeps request bodies under the 4.5 MB serverless limit


class TokenError(Exception):
    def __init__(self, code, message, status=403):
        super().__init__(message)
        self.code, self.status = code, status


def _secret() -> bytes:
    return (os.environ.get("LEDGERLINT_STATE_SECRET") or DEV_SECRET).encode()


def signing_mode() -> str:
    return "env" if os.environ.get("LEDGERLINT_STATE_SECRET") else "dev"


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _replay(baseline, changes, rid_store):
    cur = {st: {rid: dict(r) for rid, r in recs.items()} for st, recs in baseline.items()}  # records are replaced, never mutated in place
    for c in changes:
        for rid, rec in (c.get("after") or {}).items():
            st = rid_store.get(rid)
            if st is None or not isinstance(rec, dict):
                return None
            cur.setdefault(st, {})[rid] = copy.deepcopy(rec)
    return cur


def _compact(state: dict) -> dict:
    """Drop the two canonical snapshots when they can be re-derived exactly: baseline from the
    source files + confirmed recipes (deterministic), current by replaying each change's 'after'
    records. Verified at seal time; if re-derivation is not exact, the full snapshots are kept."""
    body = {k: v for k, v in state.items() if not k.startswith("_")}
    if not state.get("baseline") or not state.get("current"):
        return body
    from .mapping import build_snapshot
    from .policy import find_store
    rid_store = {}
    for c in state.get("changes", []):
        for rid in (c.get("after") or {}):
            rid_store[rid] = find_store(state["current"], rid) or find_store(state["baseline"], rid)
    base = build_snapshot(state["files"], state["recipes"])
    if base != state["baseline"]:
        return body
    cur = _replay(base, state.get("changes", []), rid_store)
    if cur != state["current"]:
        return body
    body.pop("baseline")
    body.pop("current")
    body["_derived"] = {"rid_store": rid_store}
    return body


def _expand(state: dict) -> dict:
    d = state.pop("_derived", None)
    if d is not None:
        from .mapping import build_snapshot
        state["baseline"] = build_snapshot(state["files"], state["recipes"])
        cur = _replay(state["baseline"], state.get("changes", []), d["rid_store"])
        if cur is None:
            raise TokenError("BAD_TOKEN", "session token could not be expanded")
        state["current"] = cur
    return state


def seal(state: dict) -> str:
    body = _compact(state)
    body["exp"] = int(time.time()) + TOKEN_TTL_S
    payload = _b64(zlib.compress(json.dumps(body, separators=(",", ":"), default=str).encode(), 6))
    sig = _b64(hmac.new(_secret(), payload.encode(), hashlib.sha256).digest())
    tok = payload + "." + sig
    if len(tok) > MAX_TOKEN_BYTES:
        raise TokenError("SESSION_TOO_LARGE", f"session state is {len(tok) // 1024} KB; the stateless limit is {MAX_TOKEN_BYTES // 1024} KB. "
                                              "Upload fewer or smaller files.", 413)
    return tok


def unseal(token: str) -> dict:
    if not token or not isinstance(token, str) or token.count(".") != 1 or len(token) > MAX_TOKEN_BYTES + 100:
        raise TokenError("BAD_TOKEN", "missing or malformed session token")
    payload, sig = token.split(".")
    want = _b64(hmac.new(_secret(), payload.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(want, sig):
        raise TokenError("BAD_TOKEN", "session token signature is invalid (tampered, or issued by another deployment)")
    try:
        d = zlib.decompressobj()
        raw = d.decompress(_unb64(payload), 60_000_000)
        if d.unconsumed_tail:
            raise ValueError("too large")
        state = json.loads(raw)
    except Exception:
        raise TokenError("BAD_TOKEN", "session token could not be decoded")
    if int(state.pop("exp", 0)) < time.time():
        raise TokenError("TOKEN_EXPIRED", "session expired; start a new session", 401)
    return _expand(state)
