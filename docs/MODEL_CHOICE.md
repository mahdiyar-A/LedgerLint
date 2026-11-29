# Model choice per agent role

LedgerLint has three LLM roles. The orchestrator is plain code, not an LLM. Correction and destination mapping are deterministic, with suggestions from the investigator. Every role is reached through `engine/agents/provider.py`, which offers two adapters:

- **Anthropic** (official SDK): structured outputs with `output_config.format` (JSON schema), strict tools, and `effort: "low"`.
- **OpenAI-compatible** (OpenRouter by default, or any base URL): `response_format` JSON schema in strict mode. On OpenRouter it sends `provider.require_parameters: true`, so requests are only routed to hosts that honour the schema and tools, and `reasoning.effort: "low"`.

Each role picks its provider and model from environment variables (see `.env.example`). With no key, the role falls back to its deterministic playbook and the UI says so.

## How much power each role needs

| Role | Job | Power needed | Why |
|---|---|---|---|
| Mapping | choose a record type and column → field from redacted headers and value shapes | **Low** | Short context, a closed label set and a strict schema. The deterministic matcher handles most sheets, and disagreement already lowers confidence so a person confirms. Speed and cost matter more. |
| Investigator | read-only tool loop over journals, trial balance, bank and bills; classify; pick one allowed option | **Medium–high** | This is the only open-ended reasoning in the system. It needs reliable multi-step tool use and the judgment to say "insufficient evidence". It is still bounded: at most 6 tools, a fixed option list, and a conservative merge with the playbook. |
| Verifier | check one simulated change against invariants, without the proposer's reasoning | **Low–medium** | It reviews a small, structured diff. Deterministic invariant checks run anyway and cannot be overridden. The important property is independence, so it uses a **different model family** from the investigator. |

## Defaults

| Role | Anthropic default | Open-weight default (OpenRouter) | Alternative |
|---|---|---|---|
| Mapping | `claude-haiku-5-5` | `qwen/qwen3.8-27b` (27B dense, reasoning off) | `z-ai/glm-5.3-flash` |
| Investigator | `claude-sonnet-5-5` | `deepseek/deepseek-v4.1-flash-1017` (MoE, MIT license) | `z-ai/glm-5.3` |
| Verifier | `claude-haiku-5-5` | `z-ai/glm-5.3-flash` (different family from the investigator) | `qwen/qwen3.8-27b` |

Why these open-weight picks (research on 2026-11-29: OpenRouter models API, endpoint listings and rankings; Hugging Face model cards; two independent November 2026 comparison write-ups):

- DeepSeek V4.1 Flash is the most-used open model on OpenRouter by tokens and has the largest share of tool calls, which is evidence of dependable tool use in production. It is MIT-licensed and cheap.
- GLM 5.3 Flash is a strong tool-calling model from a different lab, which keeps the verifier independent.
- Qwen 3.8 27B is a fast dense model that handles schema-constrained classification well.
- For maximum power the investigator could use a frontier model (Claude Sonnet/Opus, or a large Kimi model on OpenRouter) at higher cost and latency. The bounded design means this is not necessary.

## Caveats

- Structured-output and tool-choice support varies by OpenRouter host. `require_parameters` reduces the risk but cannot remove it.
- GLM models default to heavy reasoning, which is why effort is set to low.
- License terms for GLM and Qwen were not confirmed on their model cards. Check them before commercial use. DeepSeek's MIT license is confirmed.
- Some benchmark figures in the comparison write-ups are third-party and were not reproduced.
- The open-weight defaults were called live on the production site on 2026-11-29 (results in `docs/TEST_REPORT.md`). Two behaviours showed up only live and were fixed: the mapping model under-reports its confidence, and the investigator would answer without calling a tool unless the first turn requires one. The Anthropic adapter is tested against mocked transports only.
