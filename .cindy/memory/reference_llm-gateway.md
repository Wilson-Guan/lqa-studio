---
type: reference
title: LLM judgment backends and the company gateway
description: How LLM-assisted judgment is configured, what works today, and what is still missing for Nova AI Gateway
updatedAt: "2026-11-25T19:30:00.000Z"
---
LQA Studio can add an LLM verdict ("consistent / doubtful / inconsistent" with a reason) on top of the rule-based judgment.

- Settings hold four fields: enable switch, backend (`ollama` or `openai`-compatible), model name, endpoint, API key.
- Local path works: the owner runs ollama on this machine; `qwen3.5:4b` was tested and its verdicts and reasons were usable. This is the default until a company key exists.
- Company path: Nova AI Gateway. The app needs its own **endpoint, application-level API key and model name**; the owner was asked for them on 2026-11-25 and had not sent them yet.
- The buddy's own model access cannot be reused: Cindy's `xd` provider is host-managed and returns a redacted projection (upstream shown as `xd-gateway.invalid`, key as `gateway-key`), so the real endpoint and credential are not readable from here.
- Cheap models visible in the catalog that would suit judgment: `tencent/hy4-flash`, `qwen/qwen3.8-flash`, `z-ai/glm-5.3-flash`, `deepseek/deepseek-flash`.
- Keep the rule-based path as the default. If the LLM is off, unreachable or has no key, judgment must still complete and say why the LLM verdict is missing.
