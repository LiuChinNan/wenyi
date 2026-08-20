# Implement: Qwen3.6 截断检测 + LLM 方言/配置修复

## 执行清单（顺序）

### 1. `trans_novel/llm/errors.py`（新文件）
- [ ] `class OutputTruncationError(ValueError)`，`reason = "output_truncated"`，
      中文消息含 completion_tokens + 建议（见 design.md 契约）

### 2. `trans_novel/config.py`
- [ ] `ReasoningStyle = Literal["none", "deepseek", "openai", "openrouter", "qwen"]`（:118）
- [ ] `LLMConfig` 加 `max_tokens: int | None = None`（:121-128）
- [ ] YAML 示例注释更新（`llm:` 块，:28 附近）

### 3. `trans_novel/llm/providers/openai_compatible.py`
- [ ] `_reasoning_body()` 加 qwen 分支：
      `extra_body["chat_template_kwargs"] = {"enable_thinking": options.thinking}`

### 4. `trans_novel/llm/providers/_openai_compatible.py`
- [ ] `complete()`：`max_tokens = max_tokens or self.cfg.max_tokens`（回落全局默认）
- [ ] `_call()`：取 `finish_reason = getattr(response.choices[0], "finish_reason", None)`；
      若 `== "length"` →
      `self._emit_event("llm_truncated", stage=stage, tier=tier, finish_reason="length", completion_tokens=<sample.completion_tokens>)`
      + `raise OutputTruncationError(stage=stage, tier=tier, completion_tokens=...)`
      （在取 content 之前）
- [ ] import `OutputTruncationError`

### 5. `trans_novel/llm/base.py`
- [ ] `complete_json()` 无需改（截断在 complete() 已拦截）

### 6. `config.yaml`（项目示例）
- [ ] `reasoning_style: qwen`
- [ ] `max_tokens: 100000`
- [ ] strong tier `request_overrides` 移除 `thinking.budget`（qwen 方言不认），
      保留 `thinking: true`（options 层）

### 7. 测试 `tests/test_llm.py`
- [ ] qwen 方言映射：`build_request_kwargs(reasoning_style="qwen")` →
      `extra_body == {"chat_template_kwargs": {"enable_thinking": True/False}}`
- [ ] 截断检测：fake 响应 `finish_reason="length"` →
      `OutputTruncationError` 抛出、`json_repair` 不被调用、`llm_truncated` 事件发出
- [ ] max_tokens 回落：`max_tokens=None` + `cfg.max_tokens=100000` → kwargs 含 100000；
      显式 `max_tokens=100` → 优先 100

### 8. 测试 `tests/test_config.py`
- [ ] `max_tokens` 字段解析（YAML → LLMConfig）
- [ ] `reasoning_style: qwen` 合法

## 验证命令

```bash
uv run pytest tests/test_llm.py tests/test_config.py -x -q
uv run pytest tests/ -x -q          # 全量回归
uv run ruff check trans_novel/ tests/
```

## 风险文件 / 回滚点

- `_openai_compatible.py` — 核心改动，`_call()` 是 hot path；改完先跑 test_llm
- `config.yaml` — 用户本地配置，改前备份；若 qwen 方言服务端不认，回退
  `reasoning_style: none` + `request_overrides` 手写
- 回滚：git revert 单 commit，无迁移

## 验收映射

| 验收 | 验证方式 |
|------|----------|
| AC1 test_llm 通过 + 截断测试绿 | `uv run pytest tests/test_llm.py -x -q` |
| AC2 截断 → OutputTruncationError，json_repair 不被调用 | 单测断言（mock finish_reason="length"） |
| AC3 52+ 段批量不再 polished_mismatch2 | 用户本地重跑 `translate --polish`（config 生效后） |
| AC4 CLI 中文错误含 output_truncated | 单测 + 用户实测 |

## 完成后

- Phase 3.3 spec update：`error-handling.md` 加 OutputTruncationError +
  llm_truncated 事件；`index.md` 若有 LLM 契约段落同步
- Phase 3.4 commit（准备 message，等用户确认）