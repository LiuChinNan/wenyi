# Design: Qwen3.6 截断检测 + LLM 方言/配置修复

## 架构与边界

改动集中在 **LLM 传输层**（`trans_novel/llm/`）+ **配置层**（`config.py`），不触碰业务 agent 逻辑。

```
config.py (LLMConfig)
  ├─ reasoning_style: +"qwen"
  └─ max_tokens: int | None = None   ← 新增全局默认

llm/providers/openai_compatible.py
  └─ _reasoning_body(): +qwen 分支 → chat_template_kwargs

llm/providers/_openai_compatible.py
  └─ complete()/_call():
     ├─ max_tokens 回落: max_tokens or cfg.max_tokens
     └─ finish_reason=="length" → 写 llm_truncated 事件 + 抛 OutputTruncationError

llm/base.py
  └─ complete_json(): 无需改（走 complete()）
```

## 数据流

1. `complete(messages, tier, max_tokens=None, stage)` 
2. `max_tokens = max_tokens or self.cfg.max_tokens`（全局默认回落，显式优先）
3. `_build_request_kwargs(...)` → provider 方言（qwen → `chat_template_kwargs`）
4. `client.chat.completions.create(**kwargs)`
5. 检查 `response.choices[0].finish_reason`：
   - `"length"` → `_emit_event("llm_truncated", stage, tier, finish_reason, completion_tokens)` + `raise OutputTruncationError`（**在取 content / json 解析之前**）
   - 其他 → 正常返回 content
6. `complete_json()` → `parse_json_loose()` 只处理非截断输出

## 契约

### OutputTruncationError（新异常）

```python
class OutputTruncationError(ValueError):
    """模型输出被 max_tokens 截断（finish_reason=length）。"""

    def __init__(self, *, stage: str | None, tier: str, completion_tokens: int):
        super().__init__(
            f"模型输出被 max_tokens 截断（finish_reason=length，"
            f"completion_tokens={completion_tokens}）。"
            "请增大 llm.max_tokens 或减小批次大小。"
        )
        self.reason = "output_truncated"
```

- 继承 `ValueError` → 被 CLI 边界 `cli.py:268` 捕获，中文显示，退出码 1
- `reason` 属性与现有协议错误一致（`reviewer.py:18-23` 模式）
- **不进 tenacity 重试**：`OutputTruncationError` 不在 `retrying.py` 可重试类型列表（408/409/429/5xx），天然不重试

### 位置：放哪

`OutputTruncationError` 定义在 `llm/errors.py`（新文件）或 `llm/base.py`。
推荐 `llm/errors.py`——与 `ingest/errors.py` 风格对齐，避免 base.py 膨胀。

### llm_truncated 事件

```json
{"event": "llm_truncated", "stage": "Polisher", "tier": "strong",
 "finish_reason": "length", "completion_tokens": 8192, "ts": "..."}
```

- 通过 `_emit_event` 通道（`_openai_compatible.py` 已有，try/except 兜底）
- 事件 sink 由 orchestrator 注入（`llm_retry_wait` 同款机制）

## 兼容性

- `max_tokens=None` 且 `cfg.max_tokens=None` → 行为不变（服务端默认）
- 显式传 `max_tokens` 的调用（测试、特殊场景）→ 优先，不变
- `reasoning_style` 新增值向后兼容（Literal 扩展，旧配置仍有效）
- 其他 provider（deepseek/openai/gemini/openrouter）不受 qwen 分支影响；
  `cfg.max_tokens` 回落是通用逻辑，全部生效（gemini 已有 `max_output_tokens` 逻辑，
  需确认优先级：显式 max_tokens → 全局默认 → tier max_output_tokens → 服务端默认）

## 风险与回滚

- **风险**：`finish_reason` 字段在部分 provider SDK 可能缺失 → 用 `getattr(response.choices[0], "finish_reason", None)` 防御；缺失视为未截断
- **风险**：全局 max_tokens 默认 100k 可能超出某些 provider 上限 → 服务端会报错或截断（有截断检测兜底），config 可调
- **回滚**：纯新增逻辑 + config 字段，git revert 即可；无迁移

## 测试策略

1. `tests/test_llm.py`：模拟 `finish_reason="length"` 的 fake 响应 → 断言
   `OutputTruncationError` 抛出 + `json_repair` 不被调用 + `llm_truncated` 事件发出
2. `tests/test_llm.py`：qwen 方言映射（`chat_template_kwargs` 断言）
3. `tests/test_config.py`：`max_tokens` 字段解析（YAML → LLMConfig）
4. 现有测试全绿（回归）