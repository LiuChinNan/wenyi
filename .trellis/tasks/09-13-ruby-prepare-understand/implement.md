# Implement — prepare/understand ruby 注音抽取與語義陷阱感知

> **LEGACY**：v1 實作計畫快照存於 `research/planning-v1-legacy.md`。
> **Deprecated by** 2026-09-13 revalidation（`research/ruby-revalidation.md`）。

## 現狀：規劃中（planning）

- 本 task 目前 `status=planning`，尚未 `task.py start`。
- **goudi verdict**：**Validate first**——先跑 P0 驗證 gate，通過後才凍結 shape 並進入實作。
- 不要讓 implementation skill 繞過 planning 或要求每個 prompt 二次點頭。

## P0 — 研究 / prototype（research-only，驗證 gate）

**性質**：P0 是 research-only 的 DOM / normalize / split 證據 prototype，**不動產品碼**；prototype 腳本放 `research/`。

**目標**：構造 DOM 樣本，利用真 `_normalize_html_text` / `split_long_segments`，證明以下五點：

1. **DOM collision 被 metadata 區分**：構造 `A<ruby>梅<rt>うめ</rt></ruby>` 與 `<ruby>A梅<rt>うめ</rt></ruby>`（同 bearing `A梅〘うめ〙`），驗證候選 `meta.epub_ruby` 的 `source_start/source_end` 可區分兩個 base 起點。
2. **group_source 重組 byte-identical**：長段 split 後，ruby consumer 用**既有 group 走法**（head 段保 metadata、cont 段重組）自組 `group_source` 並驗證與原段落 byte-identical；**不直接呼叫 `AnnotationService`**（該服務只處理 `epub_annotations`/`noteref`）。
3. **ord 選第二例**：構造 `梅〘うめ〙と梅〘ばい〙`（同 surface 不同 reading），驗證 metadata 可區分兩個 occurrence 的 reading（`うめ` vs `ばい`），不默認 first-find。
4. **partial / multi-rt / whitespace**：
   - partial：`梅〘うめ〙屋敷櫻子〘こ〙` 串接只得 `うめこ`（部分注音），不補全。
   - multi-rt：`<ruby>山田<rt>やま</rt><rt>だ</rt></ruby>` 輸出 `山田〘やまだ〙`（rt 分段結構已消失）。
   - whitespace：DOM 正規化前後偏移映射正確。
5. **source/template 不變**：以相同輸入比較 prototype 與現有 extractor 的 source/template，逐字相同；僅確認標記仍存在不足以通過。split 後各片 source 與原有切片結果也須相同。

**尚未執行本 P0**。P0 通過後凍結候選 metadata shape，回 artifact review → 使用者批准 → `task.py start` → `trellis-implement` → `trellis-check`；**若 semantic projection 仍未收斂，回規劃**，不繞過完整 artifact review / 批准 / start。

**止損規則**：group/source/span 不吻合 → 先停止後續，不改 source、不偷偷切換策略。

## P1 — ingest 留證

- 在 `_segment_content`（`epub_reader.py:509-667`）的 ruby walk 處，將 `raw_length`（base 起點）與 marker reading 寫入 `Segment.meta["epub_ruby"]`（沿用 `_normalize_html_text` 的 raw→normalized boundary map 與既有 group metadata 走法）。
- 既有 `source`/`template`/segments 不變。
- 不呼叫 assembler private helper 倒置分層。
- 驗證：`Segment.meta["epub_ruby"]` 含 `source_length` 與 `items`；split 後首段保留 metadata，續段由**既有 group 走法**重組（非 `AnnotationService`）。

## P2 — 輸入接線（只接線，不重複 P3 schema）

- 把**指定的 ruby occurrence 與原文窗口**放入既有 Analyzer / Refiner 的 context 輸入；**不在此加 schema 欄位**（schema 屬 P3）。
- 沿用 `Refiner` 既有的 `existing_entry_context`（DB entry 的 `source/target/reading/type/aliases/note` 組字串），不新增 client / call 系列。
- 測試能選**第二例**（同 surface 不同 reading 的第二個 occurrence），不強依賴 NLP sidecar。
- 不為 prompt 加單測（遵循 ORCHESTRATION 約束）；確定性邏輯（計數、切分、校驗函數）仍寫測試。

## P3 — 具名 schema 與 glossary 建議 / 確認

- **前置**：需 P0/P2 已批准的 occurrence→analysis projection（未收斂則回規劃）。
- 依已批准的 occurrence→analysis projection 決定具名欄位的持久位置、型別與准入方式；**不預設直接加入** `_CHARACTER_FIELDS` / `_TERM_FIELDS` 或書級 identity 投票。
- 在既有 `prompts.py` 模板中同步該 projection 的輸入／輸出說明，沿用現有 reading／兩層義規則，不另造平行 prompt 管線。
- **不加 `GlossaryTerm` 新欄位 / DB 欄位**：具名欄位以 evidence 承載，可檢索（grep evidence），不用 note 前綴冒充。
- fixture 需通過 admission（`normalize_chapter_evidence` 白名單）/ persistence / consumer 不被清空。
- glossary 讀音/note 建議走既有 `Refiner.research/apply`；`glossary refine` 確認/`--yes`；`glossary-refine` dry-run/`--apply`。
- 普通 upsert 不同 target 才記 conflict，同 target 非空 reading/note 可覆寫；不另添自動回填/overwrite policy。
- `_term_chapter_context` 目前 first-find，接入時提供明確 occurrence 證據，不為 ruby 強制 NLP sidecar。

## P4 — 固定語料語義評估

- 語義效果無 LLM 實證；構造 `友/てき`（分歧例）vs `友/とも`（普通對照）是**本次審查才提出的構造對照**，非真書、非模型能力證據。
- 未來真實 LLM 評估：固定樣本 + 可觀測原始輸出 + 人工判定；**付費 LLM 呼叫預算獨立批准**（與 P0–P3 的確定性邏輯分開）。
- fake/mock 只驗 schema / 輸入輸出管道，**不等於語義通過**。
- 不能因為無 LLM 實證就把需求移出 acceptance。

## 每階段依賴與 AC

| 階段 | 依賴 | 可觀測驗收（AC） |
|---|---|---|
| P0 | 無（research-only 構造樣本） | 五點驗證全綠；候選 `meta.epub_ruby` shape 凍結；semantic projection 未收斂則回規劃。 |
| P1 | P0 通過 | `Segment.meta["epub_ruby"]` 寫入成功；split 後首段保留 metadata；**既有 group 走法**重組 group_source byte-identical（非 `AnnotationService`）。 |
| P2 | P1 完成 | 指定 ruby occurrence + 原文窗口進既有 Analyzer/Refiner context；能選第二例，不強依賴 sidecar。 |
| P3 | P2 完成 + 已批准 projection | evidence 中 `ruby_sense_divergence` 欄位可 grep（**不加 DB 欄位**）；glossary reading/note 建議走既有 Refiner 路徑。 |
| P4 | P3 完成 | 固定樣本 + 可觀測原始輸出 + 人工判定；付費 LLM 預算獨立批准；fake 不等於語義通過。 |

## 驗證指令

```bash
# 基線（現存測試路徑，非 v1 的 trans_novel/... 路徑）
uv run pytest tests/test_ingest.py tests/test_nlp_surface.py tests/test_glossary_agents.py tests/test_glossary.py tests/test_canonical_vote.py -q

# 目標測試（P1 後）
uv run pytest tests/test_ingest.py::TestEpubIngest::test_ruby_reading_is_embedded_in_source_with_markers tests/test_ingest.py::TestEpubIngest::test_ruby_in_source_disambiguates_azukaru_but_glossary_strips_marks -q

# lint
uv run ruff check trans_novel/ingest/epub_reader.py trans_novel/agents/analyzer.py trans_novel/glossary/store.py trans_novel/nlp/refine.py
```

## Context injection 注意（大 spec 超注入上限）

- `task.py validate` 已警告：`.trellis/spec/backend/glossary-guidelines.md` 約 161KB，超過 `context_injection.max_file_bytes`（32KB），注入時會**截斷**。
- **不能把截斷注入當已讀完**：sub-agent 對 glossary 相關完整章節需用 `Read` 直接讀取（`glossary-guidelines.md` 的 reading/export/upsert 章節）。
- 保留原 spec link 於 jsonl；在 jsonl 的 reason 中已說明「需直接 Read 完整相關章節」。
- 不改大 spec 本身。

## 既有實證基線（非新功能通過）

- 現存 command paths 可用：`tests/test_ingest.py`、`tests/test_nlp_surface.py`、`tests/test_glossary_agents.py`、`tests/test_glossary.py`、`tests/test_canonical_vote.py` 與已跑 CLI specific test。
- 既有 `234 passed + 6 subtests`（`uv run pytest tests/test_ingest.py tests/test_glossary_agents.py tests/test_glossary.py tests/test_canonical_vote.py -q`）。
- 目標測試 `4 passed`（ruby 相關 2 個 + analyzer 2 個）。
- 補證 `50 passed`（重疊，不相加）。
- 基線 ruff 綠。
- 最終 product 全 suite：`uv run pytest -q`（現在不跑全套，實作後跑）。

## 不寫 prompt 單元測試

- 遵循 ORCHESTRATION 約束：不為 prompt 新增專門單元測試檔。
- 確定性邏輯（計數、切分、校驗函數）仍照常寫測試。

## 止損規則

- group/source/span 不吻合 → 先停止後續，不改 source、不偷偷切換策略。
- 本次規劃／P0 不改 `state/` 或真 DB，不自動舊書 migration；未來產品執行正常 prepare 持久化及已確認的 glossary 寫入，依 R4 契約處理。
- 不改 `source`/`template` 儲存格式。
- 不改翻譯結果。
- 不新增獨立 DB / LLM / vote / 專門 prompt 單元測試檔。
- 舊書要證據先原 EPUB dry-run 到臨時 report 且比對 source/anchor，不能 `prepare --force`。
