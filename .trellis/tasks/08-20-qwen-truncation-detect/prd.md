# PRD: Qwen3.6 截断检测 + LLM 方言/配置修复

## Goal

让本地 Qwen3.6 模型（vLLM 服务）在长批量输出时**截断在解析前报错**，并修复 config 使其正确启用 thinking 模式与足够的输出上限。杜绝「截断 JSON 被静默修复成少项数组 → 下游等长契约才报 `polished_mismatch2`」这类延迟、误导性的错误。

## Background / 问题链（证据）

用户命令 `translate --polish` 报错：

```
错误：润色输出协议错误：polished_mismatch2, items=51, n=52
```

根因链（全部有 file:line 证据）：

1. `trans_novel/llm/providers/_openai_compatible.py:237-238` — `_call()` 只取
   `response.choices[0].message.content`，**完全忽略 `finish_reason`**。
   当 `finish_reason == "length"`（输出被 max_tokens 截断）时无感知。
2. `trans_novel/llm/json_parser.py:37-47` — `json_repair` 把截断的 JSON 宽容
   "修复"成合法的 51 项数组（`repaired=True`），截断被静默吞掉。
3. `trans_novel/agents/polisher.py:86-89` — 等长契约校验 `len(items) != n`
   才抛 `polished_mismatch2`，此时已无法区分「模型漏项」vs「截断」。
4. 崩溃批 = ch3 segments 127–178（52 段，源字符 1782，`max_chars_per_batch: 1800`）。
   最后成功批 77–126（50 段），临界点附近。
5. `config.yaml` 两个配置问题：
   - `reasoning_style: deepseek` → 发 `extra_body={"thinking": {"type": "enabled", "budget": 8192}}`
     （DeepSeek 方言），Qwen 需要 `chat_template_kwargs={"enable_thinking": ...}` — thinking 实际未正确生效。
   - 未设 `max_tokens` → vLLM 服务端默认（通常 4096）→ 52 段 JSON 输出截断。

## Qwen3.6 模型事实（HF model card + vLLM recipe）

- 默认 thinking 模式，输出 `thinking\n...response\n\n` 前缀。
- 关闭 thinking：`chat_template_kwargs={"enable_thinking": False}`（vLLM OAI API）。
- 推荐 `max_tokens=32768`（普通）/ `81920`（复杂）。
- 采样（thinking 模式）：`temperature=1.0, top_p=0.95, top_k=20`。
- 262K ctx；vLLM 启动建议 `--reasoning-parser qwen3`。
- `reasoning_content` 字段名与 `completion_tokens` 是否含 reasoning：官方文档未明确（本次不单独实测，见决策 D4）。

## 用户决策（2026-08-20）

| # | 决策 | 内容 |
|---|------|------|
| D1 | 截断后行为 | 报错不重试（截断是配置问题，重试同样截断；与 `retrying.py` 永久失败立即停止语义一致） |
| D2 | max_tokens 位置 | 全局 `llm.max_tokens` 默认值，不分档 |
| D3 | Qwen 方言 | 新增 `"qwen"` 方言（`chat_template_kwargs={"enable_thinking": ...}`） |
| D4 | thinking | 保留（`enable_thinking: true`，budget 8192 不调小） |
| D5 | max_tokens 值 | **100000**（100k）；运行 context length = 200k（`--max-model-len 200000`），100k 输出在范围内 |
| D6 | 可观测性 | 截断 → 写 `llm_truncated` 事件到 events.jsonl + 抛 `OutputTruncationError`，两者都做 |

## Requirements

### R1: 截断检测（解析前报错）
- [ ] LLM 层 `_call()` 检查 `finish_reason == "length"` → 抛新异常
      `OutputTruncationError`（协议错误层，snake_case 错误码 `output_truncated`），
      在 `json_repair` 之前拦截。
- [ ] 错误消息含中文提示 + 建议（加大 max_tokens）。
- [ ] 不重试截断（D1）。
- [ ] 新增/更新单元测试：模拟 `finish_reason="length"` 响应 → 断言抛错且
      不进入 json 解析。

### R2: Qwen 方言支持
- [ ] `ReasoningStyle` 增加 `"qwen"` 方言（`config.py:118`，
      `Literal["none", "deepseek", "openai", "openrouter", "qwen"]`）。
- [ ] openai-compatible `_reasoning_body` 支持 qwen：发
      `chat_template_kwargs={"enable_thinking": true/false}`（跟随 options.thinking）。
- [ ] 更新 `test_llm.py` 方言映射测试（`test_generic_compatible_endpoint_maps_reasoning_dialects`）。

### R3: max_tokens 配置
- [ ] 全局 `llm.max_tokens` 默认值（D2）。`LLMConfig` 加
      `max_tokens: int | None = None`。
- [ ] `complete()` 在 `max_tokens=None` 时回落全局默认（`max_tokens or cfg.max_tokens`），
      显式传入仍优先。
- [ ] `config.yaml` 示例更新为 Qwen 方言 + `max_tokens: 100000`（D3/D5）。

### R4: 错误日志可观测性（用户点名 "more error logs"）
- [ ] 截断时写 `llm_truncated` 事件到 events.jsonl
      （含 stage/tier/finish_reason/completion_tokens，`_emit_event` 通道，
      尽力而为不阻塞主流程）。
- [ ] 同时抛 `OutputTruncationError`（CLI 显示中文错误，
      含 `output_truncated` 错误码与建议）。

## Acceptance Criteria

1. `pytest tests/test_llm.py` 通过，新增截断检测测试绿色。
2. 模拟 `finish_reason="length"` 的响应 → `OutputTruncationError` 抛出，
   `json_repair` 不被调用（可单测断言）。
3. `config.yaml` 用 Qwen 方言 + max_tokens 后，`trans_novel` 对
   52+ 段批量不再出现 `polished_mismatch2`（实测或 mock 验证）。
4. 截断时 CLI 显示中文错误，包含 `output_truncated` 错误码与建议。

## Out of Scope

- polisher 失败拆半重试（review 已有类似机制，可后续单独任务）。
- 其他 provider 方言重构。
- 批量大小自动调优。
- vLLM 端 `reasoning_content` / `completion_tokens` 语义实测（D4）。