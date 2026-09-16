# Research — ruby 注音抽取與語義陷阱感知 (09-13-ruby-prepare-understand)

> **DEPRECATED** (2026-09-13 revalidation)
> 本檔結論（「reading 完全遺失」、「可無損從內聯字串還原 base」）已被 `ruby-revalidation.md` 實證修正。
> 新證據：`research/ruby-revalidation.md`（DOM collision、partial、multi-rt、first-find、bool 清空、seed caller 全書層）。
> 本檔保留作決策軌跡，不作為執行依據。

## 1. epub_reader ruby 抽取（prepare 側入口）

- 寫入點：`trans_novel/ingest/epub_reader.py:544-551`
  - `<ruby>` 節點：base 進正文，`<rt>` 讀音寫成 `〘reading〙` 緊隨 base 之後（line 550）。
  - `<rt>/<rp>` 不進正文（line 552-555）。
  - 標記常數：`_RUBY_MARK_LEFT="〘"` / `_RUBY_MARK_RIGHT="〙"` / `_RUBY_MARK_RE = re.compile(r"〘[^〙]*〙")` (line 53-55)。
- 既有工具（sibling `ruby-fix-minimal` 已落地，本 task 直接復用，**不重造**）：
  - `strip_ruby_markers(text) -> str` (epub_reader.py:670-674)：去 `〘…〙`。
  - `ruby_clean_to_bearing(source, clean_off) -> int` (epub_reader.py:677+)：clean 偏移 → bearing 偏移。
- **關鍵結論**：`Segment.source` 已保留 `〘reading〙`，ruby 資訊並未丟失，只是內聯。
  因此「抽取」= 從 `source` 解析，無需改儲存格式（符合 PRD 不做清單）。

## 2. Segment schema

- `trans_novel/ingest/models.py:22-61`：`Segment(BaseModel)`。
- 欄位：`index, source, kind, target, anchor, resource_href, cont, source_annotated, polished, meta`。
- **無 readings / ruby 欄**。有 `meta: dict[str, Any]` 兜底容器。
- `to_dict/from_dict` = `model_dump/model_validate`，新增欄位自動序列化進 chapters JSON。
- **決策**：不加儲存欄位；新增 `extract_ruby_map(source)` 純函式（derive-on-demand），呼叫方傳 `seg.source`。
  理由：source 已含 ruby，derived 無損且零 JSON 膨脹；存副本進 `meta` 會讓每章 JSON 冗餘。

## 3. understand / analyzer 證據結構

- `normalize_chapter_evidence(source_text, raw, pair)`：`trans_novel/agents/analyzer.py:597-662`。
  - 嚴格白名單：`_CHARACTER_FIELDS` (line 35-...) / `_TERM_FIELDS` (line 49)。
  - `_CHARACTER_FIELDS` 已含 `"reading"` (line 38)；`_TERM_FIELDS` 已含 `"reading"` (line 49)。
  - 三閘：source 字面命中章源文、控制字符、schema 白名單（line 602-608）。
  - **長度不設限**：描述性欄位（note/age/sexual_*/style_note）允許寫長（line 607-608，對齊 llm-output-preservation）。
- `Analyzer.analyze(sample_text)` (line 666) 與 `analyze_chapter(source_text, ...)` (line 761) 已產出 characters/terms，含 `reading`。
- `seed_glossary(store, analysis, *, final=False)` (line 684-759)：
  - 角色/術語逐條建 `GlossaryTerm` 並 `upsert_term`；`reading=_text(ch.get("reading"))` (line 716, 746)。
  - **呼叫方未傳 source_text**：preparation.py:223（非 final）、understanding.py:228（final=True）。
  - 因此目前 reading 僅來自 LLM；LLM 留空則 glossary reading 空 → 本 task 回填缺口。

## 4. glossary reading 欄現況與寫入路徑

- `GlossaryTerm.reading: str = ""`：`trans_novel/glossary/store.py:263-266`。
- 表欄 `reading TEXT` (store.py:302)；`upsert_term` 寫入（line 810-817 插入 / 834-839 / 856-861 / 890 `reading=COALESCE(NULLIF(?,''),reading)` 合併）。
- 合併分支（line 889-905）：`reading=COALESCE(NULLIF(?,''),reading)` → **既有非空 reading 不被空值覆寫**（回填安全：只補空，不蓋 LLM 值）。
- picker.py 已用 `reading` 做讀音錯配偵測（`FLAG_READING_MISMATCH`，line 33/142）。

## 5. LLM 輸出保護

- `.trellis/spec/backend/llm-output-preservation.md`：除 glossary SSOT 鍵（source/target ≤64）外，
  描述性欄位不設長度上限。`note` 屬描述性欄位，可安全附加歧義標記（chunk B）。

## 跨 task 依賴

- 依賴 sibling `ruby-fix-minimal`（in_progress）的 `strip_ruby_markers` / `ruby_clean_to_bearing` —— 已存在，本 task 直接復用。
- 本 task 不改 chapter-JSON `source` 儲存格式（與 parent 不做清單一致）。
