# 研究：understand dialog 角色過濾與 re-entry

> 證據等級：[KNOWN]=讀原始碼確認；[INFERRED]=推論待確認。所有 file:line 為 2026-09-12 當下。

## 1. 現狀（已驗證）

### 1.1 角色過濾器已存在，但只接在 translation
- `agents/char_index.py:120` `chapter_character_index(characters, *, speakers, annotated_texts, chapter_text)`：四信號併集回傳書級 characters 子集。
  - 信號 1：`meta.speaker` 白名單（`_speaker_whitelist`，source+aliases）
  - 信號 2：`<X-NER>` 解析（`_parse_xner`，取 `alias-to` 屬性值 + 標籤內層 surface）
  - 信號 3+4：章文本 grep 角色名（source/target）+ aliases（`_chapter_text_grep`）
  - 回傳 `characters` 子集（原 dict 引用）。
- **只被 `pipeline/translation.py:296`（`_chapter_char_index`）使用**，用於翻譯期說話人過濾。
- `understand dialog` 的 `_prefill_dialog`（`pipeline/understanding.py:530-554`）直接把全局 `analysis.get("characters")` 丟給 `attribute_chapter`，**完全沒接過濾器**。[KNOWN]

### 1.2 extract 不吃 characters
- `_map_chapter_evidence`（`understanding.py:261`）簽名：`(loaded, chapters, store, progress, options)`，無 characters 參數，靠 source+指紋。故「過濾角色傳給 understanding」只對 dialog 有意義。reduce 是全局歸併，非逐章。[KNOWN]

### 1.3 dialog 內部已保人工鎖定
- `attribute_chapter`（`agents/dialog_attribution.py:185-186`）：`targets` 已排除 `status in ("confirmed","mixed")`。即重跑時自動跳過人工鎖定段、只重算 auto/unresolved。[KNOWN]

### 1.4 dialog 候選門控 vs LLM 輸入
- 候選判定 `_is_candidate(seg.source,...)` 用 orig（`dialog_attribution.py:38-46,106`）
- LLM 輸入 `batch_text` 用 `seg.eff`（含 X-NER）（`dialog_attribution.py:114`）
- 白名單 `_build_speaker_whitelist(characters)` 用 characters source+aliases（`:49-59,196`）[KNOWN]

### 1.5 re-entry 機制現狀
- extract：`action_fingerprint`（MD5 of eff 文本 + rendered prompt + LLM profile，`understanding.py:88-108`），存 `chapter.meta.action_fingerprint`；變則重投（`:321-338`）。[KNOWN]
- dialog：`_prefill_dialog` 章級閘 `if any(seg.meta.status in ("auto","confirmed")): continue`（`:553`）。**只看 status，不看輸入內容** → source_annotated 變了也不重跑。[KNOWN]
- `understand` 無 `--force`（`cli.py:1289` 明文）。[KNOWN]
- NLP sidecar 校驗 `nlp_chapter_is_valid`（source_digest+analyzer_id，`runstore.py:652-689`）。
- `nlp/digest.py:92` `nlp_digest_for_v2` 基於 **source + source_annotated**（翻譯輸入戳記），證明 repo 已有覆蓋渲染源文的 digest。[KNOWN]

### 1.6 translation 的 fallback 語意（對齊目標）
`translation.py:293-307`：
- `ch_speakers=[s.meta.speaker for s in text_segs]`；`ch_annotated=[s.annotated_or_empty() for s in text_segs]`；`ch_text="\n".join(s.source...)+"\n"+"\n".join(ch_annotated)`
- `chapter_character_index(characters, speakers=ch_speakers, annotated_texts=ch_annotated, chapter_text=ch_text)`
- 空索引 → 回退書級全量 + `chapter_char_index_empty_fallback` 事件
- count ≤ 3 → 直通書級全量 + `chapter_char_index_small_passthrough` 事件
- 書級非空但回退仍空 → `ValueError`（永不空契約 R1）[KNOWN]

### 1.7 canonical 資料模型
- `canonical.json`：`{"version":1,"characters":{master:{"aliases":[...],"manual":bool}},"terms":{...},"conflicts":[]}`（`runstore.py:591-624`）
- `nlp-fix fix --alias-to/--canonical` 寫 `canonical.json`（`glossary/review_loop.py:598-656`）+ 重渲染 `source_annotated`（`apply.py:34-130`）。[KNOWN]

## 2. 設計結論（與用戶確認）

- **Q1**：只接 `_prefill_dialog`；extract/reduce 不動。X-NER 空 → 傳全量 characters。understand 與 translation 共用同一過濾器與 fallback 語意。
- **Q2**：re-entry 複用 digest/fingerprint 機制（**不用清 status 的 hack**）。dialog 改為指紋驅動：章級存 `dialog_fingerprint`；指紋含 eff + canonical 內容 hash。指紋變且段 status==auto → 重跑；status==confirmed → 跳過（人工鎖定，與 1.3 內部守衛一致）。
- **Q3**：dialog 過濾後空集/≤3 沿用 translation 的「回退書級全量」語意 + 同名事件。

## 3. 實作落點（預告，細節見 design.md）
- `understanding.py:_prefill_dialog`：每章計算 `filtered = chapter_character_index(...)`（照搬 translation.py:293-307 的輸入構造與 fallback）；計算 `dialog_fingerprint`；改章級閘為指紋驅動。
- 複用 `action_fingerprint`（`understanding.py:88`）與 `chapter_character_index`（`char_index.py:120`）為 SSOT，不重造。
- canonical hash：對 `store.load_canonical()` 內容做 MD5，摺入指紋輸入，確保 alias/master 變動也觸發重跑。

## 4. 風險/注意
- [INFERRED] dialog 白名單來自 `analysis.get("characters")`，由 reduce 重建。若用戶只跑 `--dialog` 不跑 `--reduce`，analysis 角色可能滯後於 canonical.json；指紋含 canonical hash 會強制重跑，但白名單來源仍是滯後 analysis。緩解：本 task 假定用戶跑完整 `understand`（預設 extract+dialog+reduce），reduce 先刷新 analysis。設計文件標註此 caveat。
- [KNOWN] `apply-nlp` / `nlp-fix fix` 不動 `segment.meta.status`，故 re-entry 必須靠指紋（非清 status）才能觸發——印證 Q2 選擇正確。
