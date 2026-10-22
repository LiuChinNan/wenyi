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
- **在 `llm_response` 事件中无条件写入完整 content/reasoning**：单次 LLM 调用可产生 1.6M+ 字符，使 `events.jsonl` 膨胀。**2026-08-22 架構審查 #C**：新增 `log_raw_llm_io` 配置開關（預設 `False`），僅傳輸中繼資料 `content_len`/`reasoning_len`；完整 content/reasoning 僅當 `True` 才附加。

---

## LLM Response 事件門控（7-section 模板）

> 2026-08-22 架構審查 #C：`LLMConfig.log_raw_llm_io` 控制 `llm_response` 事件是否
> 包含完整 content/reasoning。預設 `False` 避免 `events.jsonl` 單行膨脹至 1.6M+ 字符。

### 1. Scope / Trigger

- **範圍**：`LLMConfig` 配置 + provider `_call()` 事件發射。
- **觸發**：`_call()` 每次回傳前，根據 `config.log_raw_llm_io` 決定事件 payload 大小。
- **背景**：`llm_response` 事件無條件附完整 content/reasoning → `events.jsonl` 單行 1.6M+ 字符。配置門控後預設僅傳輸中繼資料。

### 2. Signatures

```python
# config.py:19-28
@dataclass
class LLMConfig:
    ...
    log_raw_llm_io: bool = False
    """是否将完整 LLM 输入/输出写入事件日志。默认关闭以避免 events.jsonl 过度膨胀。"""

# llm/providers/_openai_compatible.py:45-57
event_data = {
    "content_len": content_len,
    "reasoning_len": reasoning_len,
}
if config.log_raw_llm_io:
    event_data["content"] = content
    event_data["reasoning"] = reasoning
self.run_client.emit_event("llm_response", **event_data)
```

### 3. Contracts

- **預設行為**（`log_raw_llm_io=False`）：`llm_response` 事件僅含 `content_len`/`reasoning_len`。
- **啟用行為**（`log_raw_llm_io=True`）：`llm_response` 事件額外包含 `content`/`reasoning` 完整文本。
- **實作規則**：用 `event_data` dict 條件附加（避免 `**kwargs` 遮蔽外部參數）。

### 4. Validation & Error Matrix

| 條件 | 行為 |
|------|------|
| `log_raw_llm_io=False`（預設） | 事件含 `content_len`, `reasoning_len` |
| `log_raw_llm_io=True` | 事件額外含 `content`, `reasoning` |
| reasoning 為空 | `reasoning_len=0`，不附空字串 |

### 5. Good / Base / Bad Cases

**Good case（預設省空間）**：
```json
{"content_len": 30527, "event": "llm_response", "model": "gpt-4o", ... "reasoning_len": 0}
```

**Base case（啟用完整記錄）**：
```json
{"content": "...完整回應...", "content_len": 30527, ... "event": "llm_response", ...}
```

**Bad case（無條件寫完整 content）**：
```json
{"content": "30527字符完整文本", "content_len": 30527, "event": "llm_response", ...}
→ events.jsonl 單行 1.6M+ 字符
```

### 6. Tests Required

- `tests/test_style_vote.py::TestEventsMetadataOnly::test_default_no_raw_io` — 預設 `log_raw_llm_io=False`
- `tests/test_style_vote.py::TestEventsMetadataOnly::test_configurable_raw_io` — 可設 `True`
- `tests/test_style_vote.py::TestEventsMetadataOnly::test_kwargs_gate_default` — kwargs 預設不含 content/reasoning
- `tests/test_style_vote.py::TestEventsMetadataOnly::test_kwargs_gate_flag` — flag=True 時 kwargs 含 content/reasoning

### 7. Wrong vs Correct

#### Wrong
```python
# 無條件附完整 content
self.run_client.emit_event("llm_response", ..., content=content, reasoning=reasoning)
# → 每次調用 30KB 以上寫入 events.jsonl
```

#### Correct
```python
# 條件門控
event_data = {"content_len": content_len, "reasoning_len": reasoning_len}
if config.log_raw_llm_io:
    event_data["content"] = content
    event_data["reasoning"] = reasoning
self.run_client.emit_event("llm_response", **event_data)
```

---

## 全量 LLM I/O 審計日誌（2026-09-01 定案；2026-09-05 `09-05-llm-request-logs` 改單檔）

> 主上定案：LOG EVERY PROMPT sent to LLM + EVERY RESPONSE back，`llm.log_llm_io` 開關預設關。
> **2026-09-05 推翻舊定案（雙檔 → 單檔）**：新跑改寫單一 `state/<slug>/llm_request_logs.jsonl`，
> request 行 + response 行成對相鄰（呼叫序即檔案序），無需事後 merge 腳本配對。
> 舊 `llm_prompts.jsonl` / `llm_responses.jsonl` 屬性已刪除；既有 state 雙檔留置不遷移，
> `scrips/merge_llm_pairs.py` 照跑供舊檔配對。

### 開關與語意分離

- **`llm.log_llm_io`**（預設 `False`）：控制單一 JSONL 檔案的全量 I/O 審計。
- **`llm.log_raw_llm_io`**（預設 `False`）：控制 `events.jsonl` 中 `llm_response` 事件是否含完整 content/reasoning。
- 兩開關語意獨立，不複用。

### 檔案格式

單檔 `state/<slug>/llm_request_logs.jsonl`，一次 `complete` 呼叫 = 連續兩行（行數恆偶）：

| 行位置 | 欄位 | 說明 |
|--------|------|------|
| 行 `2k`（request） | `{ts, tier, stage, json_mode, max_tokens, messages}` | ts = 進入 `complete` 時刻 |
| 行 `2k+1`（response） | `{ts, tier, stage, content}` | ts = `_complete` 返回時刻 |
| 行 `2k+1`（error，呼叫拋錯時） | `{ts, tier, stage, content: "", error}` | 保「兩行一對」不變式不斷 |

- 行形狀 `sort_keys=True, ensure_ascii=False`（與 `log_event` 一致）。
- 不變式：行數恆偶；行 `2k`/`2k+1` 同屬一次 `complete`，同對 `stage` 一致（失敗對 error 行有 `error` 鍵）。

### 實作機制（模板方法 + pair 原子寫）

- `LLMClient.complete` 具體方法：進門記 `request_ts` 組 request record（含 `ts`）→ 委派 `_complete` → 成功組 response record / 失敗組 error record → `_emit_pair` 後原樣 `raise`（`llm/base.py`）。
- `_emit_pair(req, resp)` 持 `_io_pair_lock` 依序 `sink("request", req)`、`sink("response", resp)`——pair 鎖放 base 而非 store：store 只見單行不知配對，base 才知一次呼叫的兩行。
- provider 實作為 `_complete`（`_openai_compatible.py` / `fake.py` / `gemini.py`），不感知日誌。
- `RunStore.log_llm_io(direction, record)` / `SrtRunStore.log_llm_io`：兩 direction 皆寫 `llm_request_logs_path` 同一檔；各持實例級 `threading.Lock` 單行 append（防大行 `O_APPEND` 跨執行緒撕裂）；寫失敗 `try/except` 吞掉不中斷。
- ts 由 base 打戳進 record；store 沿用 `{ts: now, **record}` → record 自帶 `ts` 勝出（request=開始、response=完成）。
- `Runtime.bind_llm_events` / `srt.translate` 內 `config.llm.log_llm_io` 為 True 時綁 `store.log_llm_io` 為 io_sink。

### 契約

- 未綁 sink 時（store 未建立前的呼叫，如 `validate_credentials`）：丟棄記錄不報錯。
- 全文記錄不截斷（主上要求 EVERY prompt/response）。
- sink 拋錯吞掉記 `_LOGGER`，不改變模型呼叫語意（同 `_emit_event` 模式）。
- 禁止在呼叫點散落加日誌；模板方法即止（未來新增呼叫點自動涵蓋）。
- SRT 並發（`ThreadPoolExecutor`）下配對仍相鄰：pair 鎖序列化同一 client 的兩行寫入，store 寫鎖防撕裂。

### 單檔配對契約（code-spec，2026-09-05 `09-05-llm-request-logs`）

#### 1. Scope / Trigger

- 範圍：`LLMClient.complete` → io_sink → `RunStore`/`SrtRunStore.log_llm_io` → `state/<slug>/llm_request_logs.jsonl`。
- 觸發：`log_llm_io=True` 的任何新跑；跨 `llm`/`pipeline`/`srt` 三層契約變更，故需本節深度。

#### 2. Signatures

```python
# llm/base.py — sink 簽名不變，pair 由呼叫順序 + 鎖保證
def set_io_sink(self, sink: Callable[..., None] | None) -> None: ...
def _emit_pair(self, req: dict, resp: dict) -> None: ...  # 持 _io_pair_lock 依序 sink("request") → sink("response")

# pipeline/runstore.py / srt/store.py
@property
def llm_request_logs_path(self) -> str: ...  # state/<slug>/llm_request_logs.jsonl
def log_llm_io(self, direction: str, record: dict) -> None: ...  # 雙 direction 同檔，持實例 threading.Lock
```

#### 3. Contracts

- 行形狀（`sort_keys=True, ensure_ascii=False`）：request `{ts, tier, stage, json_mode, max_tokens, messages}`；response `{ts, tier, stage, content}`；error `{ts, tier, stage, content: "", error}`。
- ts：request = 進入 `complete` 時刻（base 打戳進 record，store `{ts: now, **record}` 不覆蓋）；response/error = 完成/拋錯時刻。
- 不變式：行數恆偶；行 `2k` request、行 `2k+1` response/error，同對 `stage` 一致。

#### 4. Validation & Error Matrix

| 條件 | 行為 |
|------|------|
| sink 未綁定 | 兩行皆丟棄，不報錯 |
| `_complete` 拋錯 | 寫 request + error 行後原樣 `raise`（不包裝） |
| sink / 檔案寫入拋錯 | 吞掉記 `_LOGGER`，不改變呼叫語意 |
| SRT 多線程並發 | pair 鎖保相鄰；完成序即檔案序 |

#### 5. Good / Base / Bad Cases

- Good：`2k` 行有 `messages` 無 `content`，`2k+1` 行有 `content` 無 `messages`，同 `stage`。
- Base：失敗對 `2k+1` 行 `content == ""` 且有 `error` 鍵。
- Bad：奇數行數 / `2k` 行出現 `content` / 相鄰兩行 `stage` 不一致 → 配對破裂，查 pair 鎖或外部寫入者。

#### 6. Tests Required

- `tests/test_llm_io_log.py`：單檔存在 + 舊雙檔不存在；偶數行；`2k`/`2k+1` 配對（stage 一致、request 有 `messages`、response 有 `content`）；失敗對 error 行；`complete_json` 照樣記；10 萬字符全文不斷言截斷；多線程並發 `complete` 逐對相鄰。
- `tests/test_srt.py`：flag 開單檔有行、flag 關單檔不存在。

#### 7. Wrong vs Correct

```python
# Wrong：在 complete 內 request/response 各自 _emit_io（併發下 reqA reqB respA respB 錯位）
self._emit_io("request", ...); text = self._complete(...); self._emit_io("response", ...)

# Correct：完成後 _emit_pair 原子寫兩行（request_ts 進門先記）
self._emit_pair(req_with_start_ts, resp_or_error_with_end_ts)
```

> 禁止回退雙檔：舊 `llm_prompts_path` / `llm_responses_path` 已刪除；舊 state 雙檔僅留置，`scrips/merge_llm_pairs.py` 只服務舊檔。

## batch_align_fallback 事件（2026-10-22 `10-22-batch-grep-prefix`）

- 記點：`Translator.translate_batch` 整批重試用盡、**進逐段兜底前**恰記一筆（拆半 path 內同樣只記一筆後 return，兩 path 互斥不雙記）。
- payload：`chapter`（閉包注入）、`start_index`（第一個需翻段的全章下標，非批首）、`count`（batch 段數）、`attempts`（align_retry_limit+1）、`reason`（末次 AlignmentError 訊息）。
- 管道：呼叫端 `pipeline/translation.py` 注入 `on_align_fallback` 閉包 → `store.log_event`；未注入靜默（向後相容）。
- Tests：`tests/test_translator_prefix_filter.py`（恰一筆 + None 相容）。
