# PRD：understand dialog 接線 chapter_character_index 與指紋 re-entry

## 為什麼做（Why）
用戶手動修正 person canonical（alias↔master）並跑 `nlp-fix fix` 更新 `<X-NER>` 渲染源文（`source_annotated`）後，重跑 `understand` 期望對話說話人歸屬能反映修正。現狀兩個缺口：
1. `understand dialog` 把**全局** `characters` 丟給 LLM，未用現成的章級過濾器（`chapter_character_index`），導致提示詞含無關角色、歸屬雜訊大。
2. dialog re-entry 只看 `segment.meta.status`（人工鎖定閘），`source_annotated`/canonical 變了也不重跑 → 手動修正**不傳播**到對話歸屬。

角色過濾器已存在（`agents/char_index.py:120`），只接在 translation。本 task 把它接進 `understand dialog`，並用 repo 既有 digest/fingerprint 機制修 re-entry。

## 要做什麼（What）
- W1：在 `_prefill_dialog`（`pipeline/understanding.py:530`）對每章計算 `chapter_character_index(...)`，輸入構造與 fallback 語意**完全對齊** `translation.py:293-307`，把過濾後子集傳給 `attribute_chapter`。
- W2：dialog re-entry 改為**指紋驅動**（複用 `action_fingerprint`，`understanding.py:88`）：章級存 `dialog_fingerprint`，輸入含 eff 文本 + canonical 內容 hash；指紋變且段 `status==auto` → 重跑；`status==confirmed` → 跳過（人工鎖定）。取代「清 status」hack。
- W3：X-NER 空 / 過濾 ≤3 的章回退書級全量（沿用 translation 事件名）。

## 不做什麼（What not）
- 不改 `extract`（`_map_chapter_evidence`）——它不吃 characters。
- 不改 `reduce` / `finalize_bible`——全局歸併不受影響。
- 不重造 X-NER 解析 / 角色匹配——複用 `char_index.py` 為 SSOT。
- 不引入 `--force` 旗標——re-entry 靠指紋自動觸發。
- 不動 `attribute_chapter` 內部——其 `confirmed/mixed` 段級守衛（`:185`）已正確。

## 約束
- 只對 `pipeline/understanding.py` 做最小改動；`char_index.py` 僅被 import，不被改。
- 過濾器與 fallback 語意必須與 translation 逐字一致（同一 SSOT 函式 + 同事件名）。
- 人工 `confirmed` 段在任何情況下不被自動覆寫。

## 驗收標準（可觀測）
- AC1（過濾生效）：一本有 X-NER 的書跑 `understand --dialog`，該章 dialog prompt 的 `chars_text` 僅含本章出現角色。可觀測：新增 `log_event("dialog_char_filter", chapter=ci, total=len(characters), filtered=len(filtered))`，斷言 `filtered < total` 當章含 X-NER。
- AC2（空回退）：X-NER 空的章 `filtered == total`（全量），並發 `chapter_char_index_empty_fallback` 或 `chapter_char_index_small_passthrough` 事件（與 translation 同名）。
- AC3（re-entry 傳播）：先跑 `understand --dialog` 使段 `status=auto`；手動 `nlp-fix fix` 改某章 `source_annotated`/canonical；再跑 `understand --dialog` → 該章重新歸屬（auto 段 speaker 重算，可觀測 `dialog_prefill` 事件 auto>0 或 `segment.meta.speaker` 前後變）；`confirmed` 段 `speaker` 不變。
- AC4（extract 不變）：`understand --extract` 行為與改前 byte-identical（chapter_analysis 產出不變）。
- AC5（品質）：`uv run ruff check` 與現有 `tests/` 相關用例通過（不改行為故不應有新失敗）。
