# Logging Guidelines

> 日志与可观测性约定。

---

## Overview

**本项目不使用 `logging` 配置** — 项目中没有 `basicConfig`、`dictConfig`、`setLevel` 或 `addHandler` 调用。`stdlib logging` 仅在 2 个站点用于**内部调试输出** (`llm/base.py:16`, `llm/retrying.py:23`)，从不向用户展示。

真正的可观测性采用 **双通道**：

1. **Rich console UX** — 用户交互界面 (`cli.py:107`)
2. **Per-book JSONL 事件日志** — `state/<book>/events.jsonl` (`pipeline/runstore.py:290-307`)

```python
# llm/base.py:16 — 仅 2 个 logger 站点，均未配置
_LOGGER = logging.getLogger(__name__)

# llm/retrying.py:23
_LOGGER = logging.getLogger(__name__)
```

> **禁止**：在任何模块中调用 `logging.basicConfig`、`logging.getLogger().setLevel()`、`addHandler()` 等配置方法。

---

## Log Levels

`stdlib logging` 仅用于**内部调试**，不向用户暴露：

- `_LOGGER.warning` — 重试等待事件 (`llm/retrying.py:225`)
- `_LOGGER.error` — 重试耗尽事件 (`llm/retrying.py:250`)
- `_LOGGER.exception` — 事件 sink 写入失败 (`llm/base.py:42`)

**不使用 `info`/`debug` 级别** — 所有用户可见信息通过 Rich console 输出。

---

## Structured Logging (JSONL Event Log)

### 事件日志格式

`RunStore.log_event` 追加 JSONL，字段固定为 `{ts, event, **data}`，`sort_keys=True, ensure_ascii=False` (`pipeline/runstore.py:290-299`)：

```python
# pipeline/runstore.py:290-299
def log_event(self, event: str, **data: Any) -> None:
    """追加一条 JSONL 事件，用于翻译行为、改写前后和产物对账。"""
    self.ensure_dirs()
    row = {
        "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
        "event": event,
        **data,
    }
    with open(self.event_log_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
```

### 事件名称

当前使用的事件名：

- `llm_retry_wait` — LLM 请求重试等待 (`llm/retrying.py:224`)
- `llm_retry_exhausted` — LLM 重试耗尽 (`llm/retrying.py:249`)
- `batch_glossary_extracted` — 批次术语抽取完成 (`pipeline/runstore.py:274`)

### Sink 注入

`LLMClient.set_event_sink` 绑定运行事件出口，Orchestrator 用它把重试实时写入书籍日志 (`llm/base.py:28-31`, `cli.py:767`)：

```python
# llm/base.py:28-31
def set_event_sink(self, sink: EventSink | None) -> None:
    """绑定运行事件出口；Orchestrator 用它把重试实时写入书籍日志。"""
    with self._event_sink_lock:
        self._event_sink = sink

# cli.py:767
client.set_event_sink(store.log_event)
```

### 线程安全

`_emit_event` 用 `threading.Lock` 保护 sink 调用，**sink 失败不得改变模型调用语义** (`llm/base.py:33-42`)：

```python
# llm/base.py:39-42
try:
    sink(event, **data)
except Exception:  # noqa: BLE001 - 可观察性故障不能改变模型调用语义
    _LOGGER.exception("Failed to write LLM event: %s", event)
```

---

## What to Log

- **LLM 重试事件**：等待次数、下一次尝试、实际等待时长、重试原因、错误类型、请求 ID (`llm/retrying.py:206-237`)
- **LLM 重试耗尽**：尝试次数、重试原因、错误类型 (`llm/retrying.py:239-260`)
- **批次术语抽取**：章节、起始索引、数量（用于断点续跑）(`pipeline/runstore.py:274`)
- **翻译行为/改写前后**：产物对账（由 `log_event` 调用方决定）

### 敏感信息过滤

`_error_fields()` 生成**不含请求正文、响应正文和密钥**的安全错误字段 (`llm/retrying.py:197-204`)：

```python
# llm/retrying.py:197-204
def _error_fields(self, error: Any) -> dict[str, Any]:
    """生成不含请求正文、响应正文和密钥的安全错误字段。"""
    return {
        "reason": retry_reason(error) or "not_retryable",
        "error_type": type(error).__name__,
        "status_code": error_status_code(error),
        "request_id": _request_id(error),
    }
```

---

## What NOT to Log

- **请求/响应正文**：通过 `_error_fields` 过滤 (`llm/retrying.py:197-204`)
- **API 密钥/凭据**：`_error_fields` 不包含任何密钥字段
- **用户文档内容**：事件日志仅记录元数据（事件名、计数、原因），不记录段落文本
- **PII**：术语库仅存术语原文/译文，不额外记录用户个人信息

---

## Common Mistakes

- **配置 `logging`**：禁止调用 `logging.basicConfig`/`setLevel`/`addHandler`。项目的真实可观测性是 Rich console + JSONL 事件日志，不是 stdlib logging 配置。
- **在事件日志中写入敏感数据**：`log_event` 的 `data` 参数必须过滤请求体、响应体和密钥 (`llm/retrying.py:197-204`)。
- **在业务逻辑中使用 `print()`**：所有用户输出通过 `console.print` (Rich) (`cli.py:107`)，**禁止** `print()`。
- **忽略 sink 线程安全**：`_emit_event` 必须用锁保护 (`llm/base.py:33-42`)，否则多线程 LLM 调用可能并发写入事件日志。
- **在 `log_event` 中抛出异常**：事件日志写入失败应被静默吞掉 (`llm/base.py:39-42`)，**不能**影响主流程语义。
