# 實證：翻譯 prefix 全量塞入 + 尾端逐段兜底（llm_request_logs 考古）

Run: `state/那些年_属于我的校园女神_改写/`（pipe_p1.sh，2026-09-27 → 2026-10-22）。
證據來源：`llm_request_logs.jsonl`（262MB）、`events.jsonl`、`usage.json`、`glossary.db`。2026-10-22 實測。

## Batch 大小分佈（Translator 進站請求）

- Translator 請求請求共 422 筆；分佈大宗 n=12–52（正常批）。**n=1 兜底 83 筆**。
- n=1 叢集時間軸：第 32 筆（09-28 首日）、第 528 筆、618–838 筆連續段（10-22 14:16 及 18:15–18:17 兩波）→ 兜底行為反覆發生，非一次事件。

## 首段一次性引（prefix 佔五次五節型）

1-seg 兜底請求 user prompt：
- min 15,348 / **median 113,967** / max 135,409 字（對應原文段落僅數十字）。
- 【专有名词对照表】块 min 13,351 / med 111,754 / max 133,224 字。
- system prompt 恆定 ~4,591 字（正常）。

正常批（n≥20）早期章：术语块僅 577–13k 字，**隨 run 推進單調暴增**（glossary.db 逐步入庫導致章級快照膨脹）。

## 兜底觸發直接證據

`llm_request_logs.jsonl` item 614-621（14:16:23）：
- REQ n=29 userlen=106,517 → RESP；同一 REQ n=29 重發（retry）；隨後連續 n=1 請求 userlen=104,678（**與 29 段 batch 幾乎同長**）→ 證明 `_translate_one` 全額重打章級 prefix。

失敗形態兩類（逐筆 content parse 驗證）：
1. 段數 ±1（expected 30 got 29；31→30；36→35；31→32）。
2. **JSON 截斷**：14:12–14:17 三筆 n=29 重試 + 兜底 n=1 全 PARSE_FAIL，content 停在 1,002–1,873 字、切在字串中間無右括號（`{"translations": ["我咽了咽口水…` 裸斷）。
- 对照：14:10 有 `llm_truncated` 事件（completion_tokens=32,348，finish_reason=length，tier=cheap，stage=Analyzer）→ 輸出截斷問題系統性存在；Translator 側截斷樣本反而**未**觸發 finish_reason=length 攔截就進了業務層 JSON parse（`_openai_compatible.py:292` 攔截有缺口，待查）。

## 成本

`usage.json`：1,894 calls / **39.2M prompt tokens** / 7.79M completion；strong tier（譯書）17.8M prompt / 2.1M completion；**cache_hit_rate 0.0%**（前綴逐批變動 + 每 batch 表不同 → 前綴快取理論收益全滅）。

## 代碼座標

- `trans_novel/agents/translator.py:71-170` `_call_batch`：`render_glossary(glossary_terms)` 整包入 user prompt（141 行）。
- `trans_novel/agents/translator.py:202-295`：重試 3 次（`align_retry_limit=2`）原樣重打 → 兜底 `_translate_one` 逐段呼叫 `_call_batch([source], glossary_terms, …)`，術語/上下文不縮水。
- `trans_novel/pipeline/translation.py:641-648` `chapter_term_snapshot`：`GlossaryStore.terms_in(terms, 章文本)` —— **章級** source/alias 匹配，非批級。
- `trans_novel/glossary/store.py:1157` `terms_in`：NFKC 正規化 + source/alias 匹配 + 濾 provisional（可重用，勿另起 matcher——SSOT）。
- `trans_novel/agents/prompts.py:1411` `render_glossary`：逐行渲染，不做命中過濾。
- 角色側**已是批級**：`translator.py:99-134` 只注當批說話人 rich/lock（`char_index.char_keys` speaker 口徑）；但「被提及未說話」的角色不注入——與術語側同樣粒度缺口。
- `trans_novel/agents/char_index.py:52-67` `char_keys(c, include_target)`：source+aliases+target NFKC 鍵集（SSOT，可重用於提及匹配）。

## 書籍 glossary 形態

`glossary.db`：2,903 條（欄：source/target/reading/type/gender/aliases/first_chapter/note/status/provenance/updated_at/keep/type_secondary/extra）。重寫版以中文簡→繁台灣繁體為主，大量**姿態/動作/擬態描述詞條**源文字在第 19-25 章隨處可見 → 章級匹配近似全表命中。

## 佐證範圍（寫進 spec 的既有規則）

- LLM 輸出保護原則（`.trellis/spec/backend/llm-output-preservation.md`）：僅 glossary SSOT 鍵有 `_MAX_TERM_LEN=64`；本次改動屬「截斷 INPUT 注入量」，非丟 LLM 產出，不違反該 spec（其全倉 audit 結論明列「截斷餵給 LLM 的 INPUT」不在此限）。
