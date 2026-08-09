# Error Handling

> 错误处理约定。

---

## Overview

本项目是 **CLI 应用程序**（Typer + Rich），**不是 Web API**，因此没有 HTTP 响应体 / 状态码序列化。错误处理分为三层：

1. **领域异常层**：`ingest/errors.py` 等处定义的小型异常层级
2. **协议错误层**：`ValueError` 子类 + 稳定 `snake_case` 错误码
3. **CLI 边界**：捕获 → Rich 红色消息 → `typer.Exit(1)`/`Exit(2)`

```python
# ingest/errors.py:4-13 — 领域异常层级
class IngestError(RuntimeError):
    """表示可向 CLI 用户直接展示的输入处理错误。"""

class MinerUError(IngestError):
    """表示 MinerU 请求、解析或结果处理失败。"""

class MinerUTimeoutError(MinerUError):
    """表示 MinerU 任务在限定时间内未完成。"""
```

---

## Error Types

### 领域异常 (Domain Exceptions)

- `IngestError(RuntimeError)` → `MinerUError` → `MinerUTimeoutError` (`ingest/errors.py:4-13`)：用户可见的输入处理错误
- `JsonParseError(ValueError)` (`llm/json_parser.py:12`)：模型 JSON 输出在本地修复后仍不可用
- `AlignmentError(Exception)` (`assemble/translator.py:18`)：批量段落对齐失败

### 协议错误 (Protocol Errors)

Agent 与 LLM 之间的结构化输出协议错误，使用 `ValueError` 子类 + **稳定 `snake_case` 错误码** 字符串 (`agents/reviewer.py:18-23`)：

```python
# agents/reviewer.py:18-23
class ReviewOutputError(ValueError):
    """审校模型返回了可通过缩小输入重试的结构化输出错误。"""

    def __init__(self, reason: str):
        super().__init__(f"审校输出协议错误：{reason}")
        self.reason = reason
```

协议错误码示例（`agents/reviewer.py:99-164`）：

- `malformed_json` — JSON 解析失败
- `response_not_object` — 返回不是 dict
- `completion_footer_not_last` — `complete` 字段未在末尾
- `reviewed_segments_mismatch` — 段落计数不匹配
- `invalid_issue_index` / `invalid_issue_type` / `invalid_issue_detail` / `invalid_issue_suggestion`

其他协议错误类：

- `ReviewFixerProtocolError(ValueError)` (`agents/review_fixer.py:25`) — `invalid_issue_id` 等
- `AnnotationAlignmentError(ValueError)` (`agents/annotation_aligner.py:40`) — `marker_count_mismatch` 等
- `ReviewLoopProtocolError(ValueError)` (`agents/review_loop.py:26`) — `malformed_json`、`unknown_action` 等

### 错误码约定

- 协议错误码使用 `snake_case` 稳定字符串，**不暴露给用户** — 仅用于内部重试/裁决逻辑
- 错误消息对用户可见部分为中文 (`cli.py:269`)

---

## Error Handling Patterns

### Agent 默认回退

`Agent._ask_json` / `_ask_text` 在任何异常时返回 `default` 值；若未提供 `default`，则照常抛出 (`agents/base.py:26-86`)。使用 `_RAISE` 哨兵区分"无默认"与"默认为 `None`/""" (`agents/base.py:15`)：

```python
# agents/base.py:15
_RAISE = object()  # 哨兵：未提供 default 时异常照常抛出，由调用方自理

# agents/base.py:41-54
try:
    data = self.client.complete_json(...)
except Exception:
    if default is _RAISE:
        raise
    return default
```

> 文本型辅助调用（`_ask_text`）的 `except Exception` 带有 `# noqa: BLE001` 注释，并有回退默认值的理由 (`agents/base.py:85`)。

### LLM 重试 (tenacity 选择性)

`llm/retrying.py` 使用 `tenacity` 装饰器，**选择性重试** (`llm/retrying.py:263-280`)：

- 重试 408/409/429/5xx + `x-should-retry` 显式指令 (`llm/retrying.py:108-109`)
- 尊重 `Retry-After` / `retry-after-ms` 头 (`llm/retrying.py:169-175`)
- 指数退避 + 随机抖动，上限 30s (`llm/retrying.py:25-26`)
- **永久失败立即停止**：`InvalidURL`、`LocalProtocolError`、`UnsupportedProtocol`、`SSLCertVerificationError` (`llm/retrying.py:113-120`)
- 耗尽后**重新抛出原始异常**，不包装 (`llm/retrying.py:272`)

```python
# llm/retrying.py:272
raise error

# llm/retrying.py:113-120
permanent_types = (
    httpx.InvalidURL,
    httpx.LocalProtocolError,
    httpx.UnsupportedProtocol,
    ssl.SSLCertVerificationError,
)
if any(isinstance(item, permanent_types) for item in chain):
    return None
```

### 异常链

`raise ... from error` 保持因果链 (`llm/json_parser.py:43`)：

```python
# llm/json_parser.py:43
raise JsonParseError(f"无法解析为 JSON：{raw[:200]!r}") from error
```

---

## CLI 边界与退出码 (CLI Boundary & Exit Codes)

CLI 边界统一捕获 → Rich 红色消息 → `typer.Exit` (`cli.py:268-270`, `cli.py:398-400`, `cli.py:548-550`)：

```python
# cli.py:268-270
except (IngestError, ImportError, OSError, ValueError) as error:
    console.print(f"[red]错误：{error}[/]")
    raise typer.Exit(1) from None
```

退出码约定：

| 退出码 | 含义 | 触发位置 |
|--------|------|----------|
| `1` | 运行时/输入错误（`IngestError`, `OSError`, `ValueError` 等） | `cli.py:268-270`, `cli.py:398-400`, `cli.py:548-550` |
| `2` | 用户输入校验错误（参数非法） | `cli.py:205`（输出格式校验）、`cli.py:337`（单章翻译 `ValueError`） |
| `0` | 成功 | — |

### 配置误用

`factory.py` / `providers/gemini.py` 用 `ValueError` + 中文消息报告配置错误 (`llm/factory.py:44`, `llm/providers/gemini.py:38`)：

```python
# llm/factory.py:44-48
raise ValueError(
    f"未知 provider：{provider}"
    "（支持 deepseek / openai / openrouter / openai-compatible / "
    "ollama / vllm / gemini / fake）"
)
```

---

## Common Mistakes

- **在 Agent 内部吞掉协议错误**：`_ask_json`/`_ask_text` 的默认回退仅适用于**文本/辅助调用**，结构化协议错误（`ReviewOutputError` 等）**不应**被静默回退，必须抛出供重试/裁决 (`agents/base.py:41-54`)。
- **mutation stage 用保守回退**：**写正文的阶段**（`translate`/`polish` 等 mutation stage）调用 agent 时必须走无默认回退的严格路径；畸形/等长不符的 LLM 输出必须抛 `ValueError` 子类 + snake_case code 并标 run failed、**正文不写**。保守回退（`_ask_json` 默认值）只用于辅助/文本调用；`Polisher.rewrite()` 的三种模式共用此严格契约。
- **包装原始异常**：`retrying.py:272` 故意**重新抛出原始异常**而非包装，否则调用方无法用 `isinstance` 判断错误类型。
- **在 CLI 内部捕获 `Exit`**：`typer.Exit` 应在 CLI 边界抛出，**禁止**在业务逻辑中捕获它。
- **用英文向用户显示错误**：CLI 边界消息为中文 (`cli.py:269`)，`console.print(f"[red]错误：{error}[/]")`。
- **引入自定义日志替代异常**：错误必须通过异常传播，**不**使用 `logging` 输出错误信息到用户。
