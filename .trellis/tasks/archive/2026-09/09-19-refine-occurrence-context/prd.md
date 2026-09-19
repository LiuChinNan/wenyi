# Refine注入出現文脈（前文證據）

## Goal

`glossary refine`（CLI＋web refine/research）零上下文導致瞎猜（如 `ＯＬさあん` 誤判）：注入出現文脈（命中位點前 6 段原文，最多 3 hit），讓 LLM 看見場景（含 R-18 場景）後再薦譯法。複用現貨，不新造 prompt 架構。

## Background

- refine user 模板僅 待研究術語＋已有條目（`prompts.py:1057-1065`）；system persona 已是資深R-18編輯（`:1042`）——缺的是證據槽，不是人設。
- CLI 只喂 DB 條目（`cli.py:2068-2080`）；web `_build_existing_term_context`（`speech_web.py:393`）同病。
- `grep -N` 的 N 是段內 token 窗（`render_occurrence:186-187`），非前文句；前文句走 `Occurrence.chapter/segment` → `load_chapter` 取 index 更小末段。
- `refiner.research(source, existing_entry_context)` 第二參自由文本（`refiner.py:46`）——上下文走既有參數，簽名零改。

## Requirements

- R1：`GLOSSARY_REFINE_USER` 加【出現文脈】`$occurrences` 槽（`render()` 機制；空串時整段省略不留空標題）。
- R2：新建確定性構造器（`grep_term` 子串全書命中 → 只取前 5 occurrence → 每 hit 同章往前 6 段原文純文本；`ch:seg` 標號）：CLI refine 與 web `_build_existing_term_context` 共用同一函數（SSOT，禁兩份實現）。
- R3：零 hit 跳過（不加塊）；hit 封頂 5（子串匹配全書爆量，`nlp-util --grep TERM` 即此語義）、前文封頂 6 段（LLM 節流）。
- R4：模板改動只調既有迴歸期望（byte-identical／關鍵子串），禁新增 prompt 單元測試（調度硬約束）；構造器本身寫確定性單元測試。
- R5：refine I/O 審計（2026-09-19 追加）：CLI `glossary refine`＋web refine 經 `set_io_sink(store.log_llm_io)` 接現有鏈（`llm/base.py:48`＋`runstore.py:552`），`llm.log_llm_io` 開時該書 `llm_request_logs.jsonl` 留 request/response 成對行；預設關，關時零行為變化。

## Acceptance Criteria

- [ ] `ＯＬさあん` 類有上下文術語 refine 可見【出現文脈】塊（含前文段）。
- [ ] 零 hit 術語 prompt 無空【出現文脈】標題。
- [ ] 構造器單測：給定章節→回期望文本塊（含封頂行為）。
- [ ] 既有 refine 迴歸綠；`uv run ruff check .` 綠；`uv run pytest` 相關綠。
- [ ] CLI＋web 同一構造器（grep 證無分叉實現）。

## Out of scope

- R-18 譯法規則新增（persona 已覆蓋；上下文即藥）。
- occurrence 精選交互（固定前 3 hit；挑選留後續）。
- prompt 模板新增單元測試（禁）。

## Decisions

- 槽位 (b)：模板加槽，不塞 existing_text（DB 條目與證據分離）。
- 上限：前 5 occurrence × 前 6 段（子串全書匹配必封頂）。
- B-for-all（2026-09-19 主上裁決）：不拆 A/B 雙輸出；glossary.target＝渲染後 surface 譯法（含合法敬稱如小姐/先生），translator/polisher/reviewer 照讀。垃圾閘門不動（普通名詞/整句/幻覺仍 noise；註釋/語氣/韻律/角色說明/括號仍禁）。canonical 仍手工 `nlp-fix`。
