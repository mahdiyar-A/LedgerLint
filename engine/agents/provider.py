"""LLM provider adapter.

One interface, two backends:
  * "anthropic"     — Anthropic Messages API via the official `anthropic` SDK
  * "openai_compat" — any OpenAI-compatible chat-completions endpoint
                      (OpenRouter by default; also Groq, Together, Fireworks,
                       or a local Ollama / vLLM server)

Per-role configuration (env):
  LEDGERLINT_<ROLE>_PROVIDER  anthropic | openai_compat        (ROLE = MAPPING | INVESTIGATOR | VERIFIER)
  LEDGERLINT_<ROLE>_MODEL     model id / slug
  ANTHROPIC_API_KEY           for provider=anthropic
  OPENAI_COMPAT_API_KEY or OPENROUTER_API_KEY, OPENAI_COMPAT_BASE_URL (default https://openrouter.ai/api/v1)
  LEDGERLINT_AI=off           force deterministic-only mode

If no key is configured for a role, that role is unavailable and the engine
uses its deterministic path; the UI labels this explicitly. API keys are only
read on the server and are never logged or returned.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time

ROLES = ("mapping", "investigator", "verifier")

DEFAULTS = {
    # role: (anthropic model, open-weight model on OpenRouter) — see docs/MODEL_CHOICE.md
    "mapping": ("claude-haiku-5-5", "qwen/qwen3.8-27b"),
    "investigator": ("claude-sonnet-5-5", "deepseek/deepseek-v4.1-flash-1017"),
    "verifier": ("claude-haiku-5-5", "z-ai/glm-5.3-flash"),
}

TIMEOUT_S = float(os.environ.get("LEDGERLINT_AI_TIMEOUT", "25"))


class ProviderError(Exception):
    pass


def log_event(evt: str, **fields):
    """One JSON line per model call on stdout (Vercel runtime logs). Never includes keys, prompts or record values."""
    try:
        print(json.dumps({"evt": evt, **fields}, default=str), file=sys.stdout, flush=True)
    except Exception:
        pass


def loads_json(text: str):
    """Parse a model's JSON answer, tolerating a ```json fence from hosts that ignore response_format."""
    t = (text or "").strip()
    m = re.match(r"^```(?:json)?\s*(.*?)\s*```$", t, re.S)
    if m:
        t = m.group(1)
    return json.loads(t)


def _openai_key():
    return os.environ.get("OPENAI_COMPAT_API_KEY") or os.environ.get("OPENROUTER_API_KEY")


def role_config(role: str) -> dict:
    if os.environ.get("LEDGERLINT_AI", "").lower() == "off":
        return {"available": False, "provider": None, "model": "deterministic", "reason": "LEDGERLINT_AI=off"}
    R = role.upper()
    prov = os.environ.get(f"LEDGERLINT_{R}_PROVIDER")
    if not prov:
        prov = "anthropic" if os.environ.get("ANTHROPIC_API_KEY") else ("openai_compat" if _openai_key() else None)
    if prov == "anthropic":
        ok = bool(os.environ.get("ANTHROPIC_API_KEY"))
        model = os.environ.get(f"LEDGERLINT_{R}_MODEL") or DEFAULTS[role][0]
    elif prov == "openai_compat":
        ok = bool(_openai_key())
        model = os.environ.get(f"LEDGERLINT_{R}_MODEL") or DEFAULTS[role][1]
    else:
        return {"available": False, "provider": None, "model": "deterministic", "reason": "no API key configured"}
    return {"available": ok, "provider": prov, "model": model, "reason": "" if ok else f"{prov} key missing"}


def ai_status() -> dict:
    cfg = {r: role_config(r) for r in ROLES}
    return {"available": any(c["available"] for c in cfg.values()),
            "models": {r: (c["model"] if c["available"] else "deterministic") for r, c in cfg.items()},
            "providers": {r: c["provider"] for r, c in cfg.items()}}


class Provider:
    """Interface used by agents. Implementations must raise ProviderError on any failure."""
    name = "base"
    model = ""
    role = ""
    calls = 0

    def structured(self, system: str, user: str, schema: dict, max_tokens: int = 2000) -> dict:
        raise NotImplementedError

    def tool_loop(self, system: str, user: str, tools: list[dict], execute, final_schema: dict, max_steps: int = 6, min_tools: int = 1) -> tuple[dict, list]:
        """Run a bounded tool loop. `execute(name, args) -> (result_json_str, evidence_list)`.
        Returns (final_json, transcript of tool calls)."""
        raise NotImplementedError


# ------------------------------------------------------------------ Anthropic

class AnthropicProvider(Provider):
    name = "anthropic"

    def __init__(self, model: str):
        import anthropic
        self.anthropic = anthropic
        self.client = anthropic.Anthropic(timeout=TIMEOUT_S, max_retries=1)
        self.model = model
        self.calls = 0

    def _create(self, **kw):
        self.calls += 1
        t0 = time.time()
        try:
            resp = self.client.messages.create(model=self.model, **kw)
        except self.anthropic.APIStatusError as e:
            log_event("llm_call", provider=self.name, role=self.role, model=self.model, ok=False, status=e.status_code, ms=int((time.time() - t0) * 1000))
            raise ProviderError(f"API status {e.status_code}")
        except self.anthropic.APIConnectionError:
            log_event("llm_call", provider=self.name, role=self.role, model=self.model, ok=False, status="connection", ms=int((time.time() - t0) * 1000))
            raise ProviderError("connection error or timeout")
        u = getattr(resp, "usage", None)
        log_event("llm_call", provider=self.name, role=self.role, model=self.model, ok=True, status=200, ms=int((time.time() - t0) * 1000),
                  stop=resp.stop_reason, in_tok=getattr(u, "input_tokens", None), out_tok=getattr(u, "output_tokens", None))
        return resp

    @staticmethod
    def _text(resp):
        if resp.stop_reason == "refusal":
            raise ProviderError("model refused")
        for b in resp.content:
            if b.type == "text":
                return b.text
        raise ProviderError("no text block")

    def structured(self, system, user, schema, max_tokens=2000):
        resp = self._create(max_tokens=max_tokens, system=system, messages=[{"role": "user", "content": user}],
                            output_config={"format": {"type": "json_schema", "schema": schema}, "effort": "low"})
        try:
            return loads_json(self._text(resp))
        except json.JSONDecodeError:
            raise ProviderError("invalid JSON")

    def tool_loop(self, system, user, tools, execute, final_schema, max_steps=6, min_tools=1):
        atools = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"], "strict": True} for t in tools]
        messages = [{"role": "user", "content": user}]
        transcript = []
        for step in range(max_steps + 1):
            # The first turn must call a tool: the investigator checks evidence itself before it may conclude.
            choice = {"type": "any"} if step == 0 and min_tools else {"type": "auto"}
            resp = self._create(max_tokens=3000, system=system, tools=atools, messages=messages, tool_choice=choice,
                                output_config={"format": {"type": "json_schema", "schema": final_schema}, "effort": "low"})
            uses = [b for b in resp.content if b.type == "tool_use"]
            if resp.stop_reason != "tool_use" or not uses:
                try:
                    return loads_json(self._text(resp)), transcript
                except json.JSONDecodeError:
                    raise ProviderError("invalid JSON in final answer")
            messages.append({"role": "assistant", "content": resp.content})
            results = []
            for u in uses:
                if len(transcript) >= max_steps:
                    out, ev = json.dumps({"error": "tool budget exhausted; answer now"}), []
                else:
                    out, ev = execute(u.name, u.input)
                transcript.append({"tool": u.name, "args": u.input, "result": out[:600], "evidence": ev})
                results.append({"type": "tool_result", "tool_use_id": u.id, "content": out})
            messages.append({"role": "user", "content": results})
        raise ProviderError("tool loop did not finish")


# ------------------------------------------------------------------ OpenAI-compatible (OpenRouter etc.)

class OpenAICompatProvider(Provider):
    name = "openai_compat"

    def __init__(self, model: str, base_url: str | None = None, api_key: str | None = None, transport=None):
        import httpx2
        self.model = model
        self.base = (base_url or os.environ.get("OPENAI_COMPAT_BASE_URL") or "https://openrouter.ai/api/v1").rstrip("/")
        self.key = api_key or _openai_key()
        self.http = httpx2.Client(timeout=TIMEOUT_S, transport=transport)
        self.calls = 0

    def _post(self, body):
        self.calls += 1
        body = {"model": self.model, **body}
        if "openrouter.ai" in self.base:
            body["provider"] = {"require_parameters": True}  # only route to providers that honour json_schema/tools
            body.setdefault("reasoning", {"effort": "low"})
        r = self._send(body)
        if r.status_code in (400, 404) and "provider" in body and self._mentions_routing(r):
            # No host supports every parameter: retry once with open routing. Answers are still schema-validated by the caller.
            body = {k: v for k, v in body.items() if k != "provider"}
            r = self._send(body, retry="open_routing")
        if r.status_code != 200:
            raise ProviderError(f"API status {r.status_code}: {self._err_text(r)}")
        try:
            return r.json()["choices"][0]["message"]
        except Exception:
            raise ProviderError("malformed response")

    def _send(self, body, retry=None):
        t0 = time.time()
        try:
            r = self.http.post(f"{self.base}/chat/completions", json=body, headers={"Authorization": f"Bearer {self.key}"})
        except Exception as e:
            log_event("llm_call", provider=self.name, role=self.role, model=self.model, ok=False, status="connection",
                      error=type(e).__name__, ms=int((time.time() - t0) * 1000), retry=retry)
            raise ProviderError("connection error or timeout")
        fields = {"provider": self.name, "role": self.role, "model": self.model, "ok": r.status_code == 200, "status": r.status_code,
                  "ms": int((time.time() - t0) * 1000), "retry": retry}
        if r.status_code == 200:
            try:
                j = r.json()
                ch = (j.get("choices") or [{}])[0]
                fields.update(host=j.get("provider"), finish=ch.get("finish_reason"), tools=len((ch.get("message") or {}).get("tool_calls") or []),
                              in_tok=(j.get("usage") or {}).get("prompt_tokens"), out_tok=(j.get("usage") or {}).get("completion_tokens"))
            except Exception:
                fields.update(parse="failed")
        else:
            fields.update(error=self._err_text(r))
        log_event("llm_call", **fields)
        return r

    @staticmethod
    def _err_text(r) -> str:
        try:
            e = r.json().get("error") or {}
            msg = e.get("message") if isinstance(e, dict) else str(e)
        except Exception:
            msg = r.text
        return re.sub(r"\s+", " ", str(msg or ""))[:160]

    def _mentions_routing(self, r) -> bool:
        t = self._err_text(r).lower()
        return any(w in t for w in ("no endpoints", "parameter", "provider", "routing", "support"))

    def structured(self, system, user, schema, max_tokens=2000):
        msg = self._post({"max_tokens": max_tokens, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                          "response_format": {"type": "json_schema", "json_schema": {"name": "result", "strict": True, "schema": schema}}})
        try:
            return loads_json(msg.get("content") or "")
        except json.JSONDecodeError:
            raise ProviderError("invalid JSON")

    def tool_loop(self, system, user, tools, execute, final_schema, max_steps=6, min_tools=1):
        otools = [{"type": "function", "function": {"name": t["name"], "description": t["description"], "parameters": t["parameters"]}} for t in tools]
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        transcript = []
        for step in range(max_steps + 1):
            # The first turn must call a tool: the investigator checks evidence itself before it may conclude.
            choice = "required" if step == 0 and min_tools else "auto"
            msg = self._post({"max_tokens": 3000, "messages": messages, "tools": otools, "tool_choice": choice,
                              "response_format": {"type": "json_schema", "json_schema": {"name": "conclusion", "strict": True, "schema": final_schema}}})
            calls = msg.get("tool_calls") or []
            if not calls:
                try:
                    return loads_json(msg.get("content") or ""), transcript
                except json.JSONDecodeError:
                    raise ProviderError("invalid JSON in final answer")
            # Keep the reasoning fields: reasoning models (e.g. DeepSeek) expect them back between tool calls.
            turn = {"role": "assistant", "content": msg.get("content"), "tool_calls": calls}
            for k in ("reasoning", "reasoning_details"):
                if msg.get(k):
                    turn[k] = msg[k]
            messages.append(turn)
            for c in calls:
                try:
                    args = json.loads(c["function"].get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                if len(transcript) >= max_steps:
                    out, ev = json.dumps({"error": "tool budget exhausted; answer now"}), []
                else:
                    out, ev = execute(c["function"]["name"], args)
                transcript.append({"tool": c["function"]["name"], "args": args, "result": out[:600], "evidence": ev})
                messages.append({"role": "tool", "tool_call_id": c.get("id", ""), "content": out})
        raise ProviderError("tool loop did not finish")


_OVERRIDE: dict = {}  # tests inject fake providers here


def get_provider(role: str) -> Provider | None:
    if role in _OVERRIDE:
        return _OVERRIDE[role]
    cfg = role_config(role)
    if not cfg["available"]:
        return None
    try:
        p = AnthropicProvider(cfg["model"]) if cfg["provider"] == "anthropic" else OpenAICompatProvider(cfg["model"])
    except Exception:
        return None
    p.role = role
    return p


def set_test_provider(role: str, provider: Provider | None):
    if provider is None:
        _OVERRIDE.pop(role, None)
    else:
        _OVERRIDE[role] = provider


def timed(fn, *a, **kw):
    t = time.time()
    out = fn(*a, **kw)
    return out, int((time.time() - t) * 1000)
