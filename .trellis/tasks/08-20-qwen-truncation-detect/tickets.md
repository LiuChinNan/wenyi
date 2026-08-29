# Tickets — Qwen3.6 截断检测 + LLM 方言/配置修复

TDD 垂直切片，每个 ticket = 一个可独立单测的变更单元（blocker 先做）。

## 01 — OutputTruncationError 异常类

**What to build:** 定义协议错误层新异常 `OutputTruncationError(ValueError)`，`reason="output_truncated"`，中文消息含 completion_tokens + 建议（加大 max_tokens）。供截断检测抛给 CLI 边界。

**Blocked by:** None — 可立即开始

- [ ] `trans_novel/llm/errors.py` 定义 `OutputTruncationError(ValueError)`
- [ ] `reason == "output_truncated"`
- [ ] 中文消息含 completion_tokens + 建议

## 02 — config：qwen 方言 + max_tokens 字段

**What to build:** `ReasoningStyle` 增加 `"qwen"`；`LLMConfig` 增加 `max_tokens: int | None = None`；`from_dict` 解析 `llm.max_tokens`。

**Blocked by:** None — 可立即开始（与 01 并行）

- [ ] `ReasoningStyle = Literal["none","deepseek","openai","openrouter","qwen"]`
- [ ] `LLMConfig.max_tokens: int | None = None`
- [ ] `from_dict` 读取 `llm.max_tokens`
- [ ] test_config：`max_tokens` 字段解析 + `reasoning_style: qwen` 合法

## 03 — qwen 方言映射（_reasoning_body）

**What to build:** openai-compatible `_reasoning_body` 支持 qwen：`extra_body["chat_template_kwargs"] = {"enable_thinking": options.thinking}`（跟随 options.thinking）。

**Blocked by:** 02（依赖 `ReasoningStyle` 含 `"qwen"`）

- [ ] `_reasoning_body` qwen 分支 → `chat_template_kwargs`
- [ ] test_llm：qwen 方言映射（`enable_thinking: True/False`）

## 04 — 截断检测 + max_tokens 回落（_call/complete）

**What to build:** `complete()` 中 `max_tokens = max_tokens or self.cfg.max_tokens`（全局默认回落，显式优先）；`_call()` 检查 `finish_reason=="length"` → 写 `llm_truncated` 事件（stage/tier/finish_reason/completion_tokens）+ 抛 `OutputTruncationError`（在取 content 之前，json_repair 不被调用）。

**Blocked by:** 01（异常类）、02（cfg.max_tokens 字段）

- [ ] `max_tokens or cfg.max_tokens` 回落
- [ ] `finish_reason=="length"` → `_emit_event("llm_truncated", ...)` + raise
- [ ] 防御 `getattr(response.choices[0], "finish_reason", None)`
- [ ] test_llm：截断 → 抛错 + json_repair 不被调用 + 事件发出；max_tokens 回落

## 05 — config.yaml 更新

**What to build:** 项目示例 config 改为 Qwen 方言 + `max_tokens: 100000`，strong tier 移除 `request_overrides.thinking.budget`（qwen 方言不认），保留 `thinking: true`。

**Blocked by:** 02、03

- [ ] `reasoning_style: qwen`
- [ ] `max_tokens: 100000`
- [ ] strong tier 移除 `request_overrides.thinking.budget`

## 06 — 全量回归

**What to build:** 跑 `tests/test_llm.py` + `tests/test_config.py` + 全量 pytest + ruff，确认无回归。

**Blocked by:** 01–05

- [ ] `uv run pytest tests/test_llm.py tests/test_config.py -x -q` 绿
- [ ] `uv run pytest tests/ -x -q` 绿
- [ ] `uv run ruff check trans_novel/ tests/` 绿
