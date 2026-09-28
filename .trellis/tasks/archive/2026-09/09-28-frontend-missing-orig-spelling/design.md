# Design — refine FOREIGN_LANG 原語保留 + web 错误日志

## 1. 根因链（证据）

- `ハーレム` 既有行：`type=FOREIGN_LANG / note 含「原語: 英語 harem」/ status=conflict`（实查 `glossary.db`）。
- `Refiner.apply (refiner.py:178-196)`：`type` 继承既有（FOREIGN_LANG）+ `note = suggestion.note[:64]`（LLM 新 note，prompt 从未要求带 `原語:`）→ `validate_term_claim(writer="refiner")` 命中 `store.py:727-728` 硬闸 → `ValueError("missing_orig_spelling")`。
- `speech_web._handle_glossary_refine_apply (:1127-1132)`：`except ValueError → 400 {"error": "missing_orig_spelling"}`；前端 `RefineChat.tsx:125-127` `setError(String(e))` → 裸 `ApiError: missing_orig_spelling`。
- research 路径无 validate（`refiner.research` 全程不调 validate），本次报错与 research 无关；research handler 另有独立缺陷：无 try/except、无日志（未捕获异常直接断连接）。

## 2. 边界

- 改：`glossary/refiner.py apply()`（原語合并）、`speech_web.py` 两个 refine handler（错误日志 + research 异常兜底 + 错误响应带 code/log 位点）、`frontend/src/api.ts`（ApiError 带 code/logTs 解析）、`RefineChat.tsx`（错误条显示 code + 日志位点）。
- 不改：硬闸本身（新非法写入仍拒收）、`upsert_term` 直写路径、其他 glossary 端点错误形状、events.jsonl 现有事件名。

## 3. 契约

### 3.1 原語保留（apply）

- 在 `apply()` 截断前加合并：`suggestion.note` 无 `原語:` 且 `existing.note` 有 → 从既有 note 抽 `原語:` 片段前置：`note = (frag + "；" + suggestion.note)[:64]`；frag 抽取规则：自 `原語:` 起、至 `；/。/，/,/换行/末尾` 止，strip，空则不合并。
- `原語:` 放最前，保证 64 截断永不先砍掉它（note 双轨语义不变，仍 64 硬截断 + `note_truncated` 由 web 层按原 note 长度判定，不动）。
- prompt 不动（`GLOSSARY_REFINE_SYSTEM` 零改）：LLM 不可靠 + 既有 prompt 回归测试只守散落断言；代码兜底是唯一可靠修复。后续如需 prompt 强化另开任务。

### 3.2 web 错误日志（复用 events.jsonl，不新增 state 文件）

- 用既有 `store.log_event` 通道（线程安全、零新文件，`speech-web.md §1` 禁新 state 文件红线不碰）。
- 两个 refine handler 的所有失败响应（400/409/503/500 + 未捕获异常转 500）都先 `log_event("web_error", endpoint, term/source, code, message, revision)` 再回包；成功不记（防膨胀）。
- `web_error` 行字段：`{endpoint: "refine_research"|"refine_apply", term, code, message(≤200字), revision}`；proposal/target/note 只记长度不记全文（`content_len` 模式，沿 `logging-guidelines.md`）。
- research handler 新增 `try/except ValueError → 400 / except Exception → 500`（此前裸奔）；apply 保持现有 except，但补日志。
- 错误响应形状向后兼容扩展：`{"error": <原样>, "code": <snake码或原样>, "log_event": "web_error", "log_ts": <ts>}`；旧前端只读 `error` 不破。

### 3.3 前端可追溯

- `api.ts`：`ApiError += code?: string; logTs?: string`；`request()` 从错误 JSON 解析 `code/log_ts`。
- `RefineChat.tsx` 错误条：`ApiError 400 (missing_orig_spelling) · 已记日志 <logTs>`；无 logTs 时回退原样（兼容旧包）。

## 4. 数据流

```
LLM suggestion.note(无原語) → apply() 合并既有frag → [:64] → validate(过) → upsert + set_keep + glossary_refine事件
handler失败 → log_event(web_error, endpoint/term/code/revision) → 400/500{error,code,log_event,log_ts} → 前端错误条(code+logTs)
```

## 5. Trade-offs

- 合并 vs prompt 强制：选合并。prompt 强制 LLM 仍可能漏，且 refine 输出 schema 无 type 不知何时该带；合并零 LLM 成本、确定性。
- events.jsonl vs 新 `web_errors.jsonl`：选前者。新文件需 state 治理 + 锁 + 清理策略；events 已有 `log_event` 锁与审计习惯，`grep web_error` 即达「免复现」目标。
- research 异常转 500 + 日志 vs 保持裸奔：转 500 会吞 traceback，但 500 行进日志后可用 `llm_request_logs.jsonl` 对同一 term/time 找回 LLM 侧细节；连接断开则什么都查不到。

## 6. 兼容与回滚

- 兼容：`error` 字段原样保留；`code/log_ts` 只增不改；`note` 合并仅在「新缺旧有」时触发，其余输入 bytes 一致。
- 回滚：单文件回滚 `refiner.py` 即回旧拒收行为；handler 日志行删除不影响读写语义；前端改动纯展示。
