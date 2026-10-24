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
- `OutputTruncationError(ValueError)` (`llm/errors.py:4`)：模型输出被 `max_tokens` 截断（`finish_reason=length`），`reason="output_truncated"`；**配置问题，不重试**，CLI 边界显示中文建议（增大 `llm.max_tokens` 或减小批次）
- `EmptyContentError(ValueError)` (`llm/errors.py:29`)：thinking 模型烧尽输出预算、正文为空（`finish_reason=stop` 但 `content==""` 且 `len(reasoning)>0`），`reason="empty_content"`；**不重试**（原输入重投已证无效且昂贵），CLI 边界显示中文建议（减小批次 / 降低 `reasoning_effort` / 关闭 thinking）。Agent 层（仅 polisher）捕获后批 >1 段且未砍过 → 对半拆两份各重投一次（缩短思考长度），单段或已砍过 → 上抛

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
- `PolisherError(ValueError)` (`agents/polisher.py:20`) — `polished_mismatch`、`malformed_json`、`invalid_polished_item`、`empty_polished_item`；`reason` 保持稳定 snake_case（`polished_mismatch`），items/n 等调试细节经 `detail=` 进消息而非错误码
  - 恢复分级（2026-08-24 修订）：`empty_polished_item` 实测多为「模型合并相邻段后补空串凑数」的位移错误（实例：25 段批 [1]+[2] 合并、尾部补 `""`），与 mismatch 同族，走完整批次纠偏重投（最多 2 轮，不缩批）；仅 `invalid_polished_item`（null/非字符串）硬抛。勿再凭空想把 empty 归为不可恢复。
  - `fractional_polished_index`（真分数索引）和 `duplicate_polished_item`（按索引排序后相邻 text 去空白相同且对应 source 不同）为实测段复制漂移：不走纠偏重投，批 >1 且尚未砍半时对半重投一次；与 `empty_content` 共用砍半上限。`float.is_integer()` 索引无损转 int；其余索引类型错误（含 bool）仍为 `invalid_polished_item` 硬抛。缺 source、不相邻或 source 相同的重复 text 不触发检测。
  - **输出契约（2026-08-25 索引化）**：`{"polished":[{"i":<int>,"text":<str>},…]}`。校验序：① 非 list → `polished_mismatch`（纠偏）；② 元素形状/型别 → `invalid_polished_item`（硬抛；float 整数值先无损转 int）；③ text 空白 → `empty_polished_item`（纠偏）；④ 索引集合 ≠ {0..n-1}（缺/重/越界）→ `polished_mismatch`（纠偏，detail 列缺/重索引）。全过后按 `i` 升序取 `text` 返回——乱序自动重排零成本。**禁止恢复纯字符串数组兼容分支**（双协议扩大漂移面）。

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

### 输出截断 (Output Truncation)

`OpenAICompatibleBaseClient._call()` 在取 `content` / 解析 JSON **之前**检查 `finish_reason`，`"length"` 时写 `llm_truncated` 事件到 `events.jsonl` 并抛 `OutputTruncationError` (`llm/providers/_openai_compatible.py:239-256`)：

- **不重试**：截断是配置问题（`max_tokens` 过小 / 批次过大），重试只会重复消耗 token
- **不静默修复**：截断 JSON 若被 `json_repair` 宽容修复成少项数组，会静默破坏等长契约（`polished_mismatch` 只在下游暴露）——必须在解析前拦截
- `reason="output_truncated"` 供内部裁决；用户可见中文消息含 `completion_tokens` 与修复建议

**max_tokens 优先级链**（OpenAI-compatible 家族 `_openai_compatible.py:219` 与 Gemini `gemini.py:227` 共用同一契约）：

```
显式 complete(max_tokens=...) → 全局 llm.max_tokens → tier 配置 max_output_tokens → 服务端默认
```

- 全局 `llm.max_tokens` 是**默认值不是上限**：显式传入始终优先（`max_tokens or cfg.max_tokens`）
- `None` = 交给服务端默认；`Field(ge=1)` 拒绝 0/负数 (`config.py:130`)
- 新增 provider 时必须实现同一优先级链，否则「全局」配置静默失效（Gemini 曾漏接，ora-1 审查捕获）

**Qwen 方言 gotcha** (`llm/providers/openai_compatible.py:47-48`)：

- `reasoning_style: "qwen"` → `extra_body["chat_template_kwargs"] = {"enable_thinking": options.thinking}`
  （vLLM 專用原始體透傳；deepseek/openai/openrouter 各有不同方言語義，勿混用）
- Qwen 預設 thinking 模式：**thinking tokens 計入 completion_tokens**，長思維鏈會加速撞 `max_tokens`
  → 截斷時 `completion_tokens` 通常貼近上限，屬正常表徵而非 bug
- vLLM 建議 `--reasoning-parser qwen3`；Qwen 系服務端只認 `chat_template_kwargs`，
  不認 `reasoning_effort`（那是 openai/deepseek 方言）

**Strata 方言 gotcha（2026-10-26，詳見 `strata-provider.md`）**：

- 必須 `reasoning_style: "openai"`（頂層 `reasoning_effort`）；但實測
  `low`/`medium`/`high` **不分級**，只有 `thinking=false → "none"` 有效。
- **`content: null` + HTTP 200**：輸入超 ctx 或 reasoning 吃光預算時，服務端
  回 200 且 `message.content` 為 `null`（僅 `reasoning_content`），**不拋錯**
  ——與 vLLM 的 `finish_reason=length` 攔截不同路徑，勿假設會被
  `OutputTruncationError` 接住。

**Validation & Error Matrix**（`llm/providers/_openai_compatible.py:239-256`）：

| 条件 | 行为 | 事件 |
|------|------|------|
| `finish_reason == "length"` | 抛 `OutputTruncationError`，不重试，`json_repair` 不被调用 | `llm_truncated`（stage/tier/finish_reason/completion_tokens） |
| `finish_reason == "stop"` 且 `content==""` 且 `len(reasoning)>0` | 抛 `EmptyContentError`，不重试（仅 openai-compatible 家族；Gemini 无案例未动） | —（落盘由 polisher 的 `polish_structural_error` / `polish_errors.jsonl` 负责，reason=`empty_content`） |
| `finish_reason == "stop"` 且 `content==""` 且 `reasoning==""` | 不拦，维持原行为（返回空串） | — |
| `finish_reason` 其他（stop/tool_calls，content 非空） | 正常返回 `content` | — |
| 显式 `max_tokens` 缺省 + `cfg.max_tokens` 有值 | 回落全局默认 | — |
| `llm.max_tokens` 为 0/负数 | `ValidationError`（`Field(ge=1)`） | — |

**Tests Required**（断言点，`tests/test_llm.py` TestOutputTruncationDetection / `tests/test_llm_gemini.py`）：

- 截断响应 → `reason == "output_truncated"`、消息含 `output_truncated` 错误码、事件 `llm_truncated` 字段齐全
- 截断响应 → SDK 调用次数 == 1（不重试）
- 截断在 `json_repair` 前拦截（mock `parse_json_loose` 抛 `AssertionError`）
- Gemini：全局 max_tokens 回落生效；显式值仍优先

**Wrong vs Correct**：

```python
# Wrong：只取 content，忽略 finish_reason（截断 JSON 被 json_repair 静默修复成少项数组）
content = response.choices[0].message.content
items = parse_json_loose(content)   # 51 项 ≠ 52 → 下游 polished_mismatch 才暴露

# Correct：解析前拦截
if response.choices[0].finish_reason == "length":
    raise OutputTruncationError(stage=stage, tier=tier, completion_tokens=...)
content = response.choices[0].message.content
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
- **错误码里塞调试细节**：`reason` 必须是稳定 snake_case 错误码（供测试断言与内部裁决），items/n 等调试细节走 `detail=` 进消息——把细节拼进错误码会让测试断言脆弱（`polished_mismatch2, items=1, n=2` 曾破坏 4 个单测）。
- **忽略 `finish_reason`**：截断检测必须在取 `content` / `json_repair` 修复**之前**——`finish_reason=="length"` 时截断 JSON 会被宽容修复成少项数组，静默破坏等长契约。
- **在持久化前串联可选后处理**（2026-08-25 实证）：mutation 主产物落盘之前不得调用任何可选增强阶段（如批内内联 polish）——增强阶段抛出会让主产物从未写入 segment，异常直达章级中止，昂贵结果蒸发。正确形态：主产物先落盘 + 段级状态旗标（见 `polish-pipeline.md` 的 `Segment.polished`），增强阶段独立成遍、逐子批 defer-friendly。

---

## Scenario: thinking 模型空回應（EmptyContentError）恢復契約（2026-08-25）

### 1. Scope / Trigger

- Trigger：跨層錯誤分類契約。thinking 模型把 completion 預算燒在 reasoning 上，
  `finish_reason=stop` 但 `content=""` → provider 拋
  `EmptyContentError`（`llm/errors.py:33`，ValueError 子類，`.reason="empty_content"`）。
- 實證：全書審校 43 分鐘 run 因此整輪 abort（兩次，見
  `reviews/review-20260825-17*/result.json` termination=error）。

### 2. 契約

- **任何「按塊自適應恢復」的 except 清單必須同時涵蓋協議錯誤與傳輸級空回應**：
  - `orchestrator.review_adaptive`：`except (ReviewOutputError, EmptyContentError)`
    （拆半重投 + 單段有限重試）
  - polisher 同類（`polisher.py:299` 共用 empty_splits 上限）
- **新增 ValueError 子類錯誤時的檢查點**：grep 所有 `except ReviewOutputError`
  / `except PolisherError` 式的恢復清單，判斷新錯誤是否屬於同一恢復語義層。
  漏加 = 穿透直達 run 級 abort。

### 3. Validation & Error Matrix

| 條件 | 行為 |
|---|---|
| chunk >1 且 EmptyContentError | 記 `review_chunk_split(reason=empty_content)`，拆半各重投 |
| 單段且重試未耗盡 | 記 `review_singleton_retry`，同輸入有限重試 |
| 單段且重試耗盡 | 記 `review_singleton_failed`，上拋 |

### 4. Wrong vs Correct

#### Wrong
```python
except ReviewOutputError as error:   # EmptyContentError 穿透 → 整輪 abort
    return review_adaptive(chunk_base, chunk[:mid]) ...
```
#### Correct
```python
except (ReviewOutputError, EmptyContentError) as error:
```

### 5. Tests Required

- `tests/test_orchestrator.py::test_review_filters_glossary_per_chunk` 所在套件；
  EmptyContentError 屬 ValueError 子類，恢復路徑由 `review_chunk_split`/
  `review_singleton_*` 事件斷言覆蓋。

---

## Convention: LLM 協議校驗分層——響應級 raise、條目級丟棄記錄（2026-08-25）

**What**：結構化輸出校驗分兩層，容錯語義不同：

| 層級 | 例子 | 行為 |
|---|---|---|
| **整響應級** | 非 JSON / 非對象 / 缺 `complete:true` / 列表欄位缺失 | raise 協議錯誤（snake_case reason），無法部分搶救 |
| **條目級** | 單條非對象 / source 不在批內 / verdict 非法 / merge_into 指向非法目標 | 丟棄該條 + 記入 `dropped_unknown`（或等價記錄），其餘條目照常 |

**Why it matters**：真實模型（OpenAI-compatible）實測會①把 `complete` 放在中間
鍵位、②在 reviews 列表混入字符串條目。位置性檢查（"complete 必須是最後一鍵"）與
條目級 raise 都已在真實 run 中炸掉整批——前者對無進度回執語意的階段純屬脆弱，
後者讓一條壞數據綁架整批有效判定。

**Wrong vs Correct**：
```python
# Wrong：條目級畸形直接 raise，一顆老鼠屎壞一鍋粥
if not isinstance(item, dict):
    raise GlossaryReviewError("review_not_object")

# Correct：丟棄並記錄，其餘條目照常
self.dropped_unknown.append(f"review_not_object:{item!r}"[:120])
continue
```

**判斷規則**：寫新 agent 的輸出校驗前先問——這個違反是「整包不可信」還是
「單條可隔離」？只有前者才 raise；後者一律 drop+record。另：無進度回執語意的
階段，**不要**強制 `complete` 的鍵序，只校驗存在且為真。

**Tests Required**：
- `tests/test_glossary_agents.py::TestGlossaryReviewer::test_entry_level_malformed_items_dropped_not_raised`
- `::test_complete_not_last_with_extra_key`
- `::test_malformed_output_handling_and_no_db_change`
