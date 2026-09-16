# Planning v1 — 原始規劃文檔快照（2026-09-13 重做前備份）

> 本檔完整保留重做前的 prd.md / design.md / implement.md / research/ruby-recon.md 原文。
> 重做後 current docs 已依 2026-09-13 revalidation 重寫；本快照為決策軌跡，不作為執行依據。
> 各段標明原檔路徑與原始行數，便於比對。

---

## 1. 原 prd.md（38 行）

原檔路徑：`.trellis/tasks/09-13-ruby-prepare-understand/prd.md`（重做前 38 行）

```markdown
# PRD — prepare/understand ruby 注音抽取與語義陷阱感知

## 規劃重開（2026-09-13）
- [KNOWN · HIGH] 使用者要求重新以第一性原則、對抗性審查、`geju`／`goudi` 檢視方案，優先沿用既有 refine 函式、資料結構與 prompt；回覆使用臺灣繁體中文。
- `implement`／`code-review` 用於檢查可實作性與規範／需求兩軸；本次要求不是實作或 commit 授權。
- 下列初稿以及 `design.md`／`implement.md`／`research/ruby-recon.md` 的結論待重新驗證，不代表已核准；特別是「reading 完全遺失」與「可無損從內聯字串還原 base」不得當成既定事實。
- 保留初稿作決策軌跡；完成實證研究後，以明確的修訂與取代關係收斂需求、非目標及可觀測驗收。

## Why
當前 `prepare`（epub_reader）把 ruby 寫成 `漢字〘かな〙` 內聯進 `Segment.source`，匹配時剝棄；
`understand`（角色/術語分析）只看表面 kanji。日作者常用：
- **当て字 / 熟字訓**：表記漢字義與讀音義無關（如「莫迦（ばか）」）。
- **欺瞞読み / 偽りの読み**：故意讓讀音背叛表記義（「寫作朋友、讀作敵人」式伏筆）。
現有管線完全丟失 reading，導致：glossary 的 `reading` 欄空缺、譯者/分析看不到歧義、
術語消歧少一維關鍵證據。

## What（初步範圍，設計前需研究）
1. `prepare`：抽取 ruby reading 為 segment 級獨立欄位（如 `segment.ruby_map`：
   `[(base_span, reading), ...]` 或 `segment.readings: list[str]`），**原 `source` 仍留 `〘…〙`**
   （組版相容，不動 child1 的 stripped 匹配契約）。
2. `understand`：分析時比對「表記字面義」與「讀音義」，對異常（当て字/欺瞞読み）標 `ruby_sense_divergence`
   旗標，供 glossary/角色卡引用。
3. glossary：人名/術語 upsert 時填入 `reading`（來自 ruby_map），並在 `reading` 與 `source` 字面義
   衝突時於 note/標記提示。

## 研究（實作前必做）
- `epub_reader` 現有 ruby 抽取邏輯（line 544-553）與 `Segment` schema（pydantic 欄位）。
- `understand` / `analyzer` 角色證據結構（`normalize_chapter_evidence` 等）可加欄位處。
- glossary `reading` 欄現況與寫入路徑。
- LLM 輸出保護原則（`.trellis/spec/backend/llm-output-preservation.md`）：description 欄位不設長度上限。

## 不做（待設計確認）
- 不重寫 source 儲存（ruby 留 `source` + 另存 readings）。
- 不自動改譯文（只暴露資訊，決策留人/LLM）。

## Acceptance（待設計細化）
- 真實書帶 ruby 詞：glossary 條目 `reading` 非空的佔比提升；分析產出 `ruby_sense_divergence` 標記可檢索。
- 現有 `prepare`/`understand` 測試不回歸。
```

---

## 2. 原 design.md（84 行）

原檔路徑：`.trellis/tasks/09-13-ruby-prepare-understand/design.md`（重做前 84 行）

```markdown
# Design — prepare/understand ruby 注音抽取與語義陷阱感知

## 範圍與目標

把現有「內聯在 `Segment.source` 的 `〘reading〙`」轉化為可被 prepare/understand/glossary
消費的獨立資訊，並在 glossary 回填 reading、在分析暴露表記/讀音義歧義。

三個子目標拆成兩個實作 chunk（A 確定性可測；B 為 LLM 判斷，觸 prompt，需 review）：

- **Chunk A（prepare + glossary）**：derive-on-demand 抽取 ruby + glossary reading 回填。確定性、可單測。
- **Chunk B（understand 歧義旗標）**：`ruby_sense_divergence` 旗標，LLM 判斷當て字/欺瞞読み。

## 契約與邊界

### 不變式（硬約束）
- **不改 chapter-JSON `source` 儲存格式**：ruby 仍留 `source`，供組版。`extract_ruby_map` 為解析，不寫回。
- 復用 sibling `ruby-fix-minimal` 的工具 `strip_ruby_markers` / `ruby_clean_to_bearing`，不重造。
- 不動 assemble / html_renderer（ruby 仍由 template DOM 保留）。
- 不自动改譯文：只暴露資訊，決策留人/LLM。

### Decision 1 — `extract_ruby_map`（prepare 側）
- 位置：`trans_novel/ingest/epub_reader.py`，新增純函式（與 `_RUBY_MARK_RE` 同模組）。
- 簽名：`extract_ruby_map(source: str) -> list[tuple[str, str]]`
  回傳 `[(base_span_text, reading), ...]`，base 為被注音的漢字片段，reading 為 `〘…〙` 內容。
- 實作：掃 `source`，對每個 `_RUBY_MARK_RE` 命中，取其前最近一段非標記文字作 base（或按位置配對：
  marker 緊隨其 base 之後，base = marker 前的連續非標記字元 run）。
- **不新增 Segment 儲存欄位**：呼叫方傳 `seg.source` 即為「segment 級獨立存取」。
  理由：source 已含 ruby，derived 無損且零 JSON 膨脹；存副本違反 PRD 不做清單。
- 單測：來自 `source` 字串即可，不需真書。

### Decision 2 — glossary reading 回填（glossary 側）
- 擴充 `Analyzer.seed_glossary(self, store, analysis, *, final=False, source_text: str | None = None)`。
- 回填邏輯（僅當 entry `reading` 為空且 `source_text` 提供時）：
  1. `clean = strip_ruby_markers(source_text)`；在 `clean` 中 `find(entry.source)` 得 `[c_start, c_end)`。
     找不到 → 不回填（留空）。
  2. 用 `ruby_clean_to_bearing` 把 `c_start`/`c_end` map 回 bearing 偏移 `b_start`/`b_end`（source 含 `〘…〙`）。
  3. 收集 `source[b_start:b_end]` 內所有 `_RUBY_MARK_RE` 命中，依序取其 reading 串接為 `reading`。
     （多 base 詞如 `梅屋敷櫻子` 會拼出 `うめ…こ` 全讀音。）
  4. 建 `GlossaryTerm` 時填入該 `reading`。
- 安全性：`upsert_term` 合併分支 `reading=COALESCE(NULLIF(?,''),reading)`（store.py:890）
  → 既有非空 reading 不被空值覆寫；本回填只補「LLM 留空」者，不蓋 LLM 值。
- 呼叫方改動：
  - `trans_novel/pipeline/preparation.py:223` 傳 `source_text=chapter source`。
  - `trans_novel/pipeline/understanding.py:228` 傳 `source_text=chapter source`。
  （兩處呼叫點皆握有章 source，就地傳入，無需新參數穿透鏈。）

### Decision 3 — `ruby_sense_divergence`（understand 側，Chunk B，需 review）
- 性質：當て字/熟字訓/欺瞞読み 是「表記字面義 ≠ 讀音義」，本質需語意判斷 → 走 LLM 判斷，非確定性 heuristic。
- 擴充：
  - `analyzer.py` `_CHARACTER_FIELDS` / `_TERM_FIELDS` 各加 `"ruby_sense_divergence"`（bool）。
    `normalize_chapter_evidence` 已對這些欄位走 `_clean_field` 白名單，自動准入（boolean 視為字串清洗，空→""）。
  - analyzer prompt（`prompts.py` 角色/術語 schema）加 `ruby_sense_divergence` 欄位說明：
    「當表記漢字義與讀音（ruby）義明顯無關或故意背叛時（当て字/欺瞞読み）設 true」。
  - glossary 落點：當 `ruby_sense_divergence` 為 true 且 `reading` 非空，在 entry `note` 前綴 `〔表記義≠讀音義〕`
    （note 為描述性欄位，無長度上限，對齊 llm-output-preservation）。
- 不新增 DB 欄位：歧義標記以 note 前綴 + evidence 欄位承載，可檢索（grep note / 查 evidence）。
- 驗收：`ruby_sense_divergence` 可從分析 evidence 取出；glossary note 含前綴可 grep。

## 資料流

```
epub_reader 寫 source = 漢字〘reading〙
        │
        ├─ extract_ruby_map(source)  ← Chunk A 純函式（derive-on-demand）
        │        │
        │        └─ seed_glossary(source_text=chapter source)
        │                 └─ reading 回填 → GlossaryTerm.reading（非空比提升）
        │
        └─ analyze_chapter → characters/terms 含 reading + ruby_sense_divergence(Chunk B)
                 └─ seed_glossary → glossary note 前綴〔表記義≠讀音義〕
```

## 風險與取捨

- **多 base 詞 reading 拼接順序**：依 source 中 marker 出現序，正確反映作者注音順。已藉 bearing 偏移保序。
- **base 配對**：marker 恆緊隨 base，base = marker 前連續非標記 run；嵌套 ruby 罕見，先不處理（YAGNI）。
- **Chunk B prompt 變動敏感度**：analyzer prompt 改動影響全書分析。採增量最小改動 + 既有回歸測試守衛；
  不為 prompt 加單測（遵循 ORCHESTRATION 約束）。**Chunk B 實作前需使用者 review 確認。**

## Rollout / Rollback

- Rollout：Chunk A 先合（確定性、風險低）；Chunk B 後合（需 review）。
- Rollback：本 task 全為 additive（新函式 + 欄位 + 前綴），無 schema migration；
  git revert 即回退，glossary 已寫 reading/note 前綴不回滾但不影響功能（舊版忽略未知 note 前綴）。
```

---

## 3. 原 implement.md（70 行）

原檔路徑：`.trellis/tasks/09-13-ruby-prepare-understand/implement.md`（重做前 70 行）

```markdown
# Implement — prepare/understand ruby 注音抽取與語義陷阱感知

## 執行順序（兩 chunk，A 先 B 後；B 需 review gate）

### Chunk A — prepare 抽取 + glossary reading 回填（確定性，可單測）

1. **`extract_ruby_map`**（`trans_novel/ingest/epub_reader.py`，緊鄰 `_RUBY_MARK_RE`）：
   - 新增 `def extract_ruby_map(source: str) -> list[tuple[str, str]]`。
   - 掃 `source`，對每個 `_RUBY_MARK_RE` 命中：reading = marker 內容去邊界；
     base = marker 前最近一段連續非標記字元 run（非空才收）。回傳 `[(base, reading), ...]`。
   - 無 marker → `[]`；純函式、零副作用。

2. **回填進 `seed_glossary`**（`trans_novel/agents/analyzer.py:684`）：
   - 簽名加 `source_text: str | None = None`。
   - 角色/術語建 `GlossaryTerm` 前，若 `_text(ch.get("reading"))` 為空且 `source_text` 提供：
     呼叫私有 `_backfill_reading(source_text, entry_source)` 得 reading，非空則填入。
   - `_backfill_reading(source_text, token)`：
     `clean = strip_ruby_markers(source_text)`；`i = clean.find(token)`；`i<0` → `""`；
     否則 `b_start = ruby_clean_to_bearing(source_text, i)`，`b_end = ruby_clean_to_bearing(source_text, i+len(token))`；
     收集 `source_text[b_start:b_end]` 內所有 `_RUBY_MARK_RE` 命中 reading，依序串接返回。
   - 既有 reading 非空者不動（upsert 合併分支已 COALESCE 保護）。

3. **呼叫方傳 `source_text`**：
   - `trans_novel/pipeline/preparation.py:223`：`seed_glossary(glossary, analysis, source_text=<本章 source>)`。
   - `trans_novel/pipeline/understanding.py:228`：`seed_glossary(glossary, analysis, final=True, source_text=<本章 source>)`。
   （兩處皆握有章 source；就近取 `chapter` 的 segments source 拼接或傳 chapter 物件。）

4. **單測**（確定性邏輯，允許寫測試）：
   - `tests/test_epub_reader_ruby.py`（或就近現有 epub_reader 測試）：
     - `extract_ruby_map("梅〘うめ〙屋敷櫻子〘こ〙")` → `[("梅","うめ"),("子","こ")]`。
     - 多 base 詞回填：`_backfill_reading("梅〘うめ〙屋敷櫻子〘こ〙", "梅屋敷櫻子")` → `"うめこ"`。
     - token 不在 source → `""`（不回填）。
     - 無 marker 文本 → `[]` / 回填 `""`。
   - 既有 `prepare`/`understand` 測試不回歸（跑 `pytest trans_novel/ingest trans_novel/agents trans_novel/glossary`）。

### Chunk B — understand 歧義旗標（LLM 判斷，觸 prompt，需 review gate）

5. **欄位擴充**（`trans_novel/agents/analyzer.py`）：
   - `_CHARACTER_FIELDS` 與 `_TERM_FIELDS` 各加 `"ruby_sense_divergence"`。
   - `normalize_chapter_evidence` 自動准入（白名單 `_clean_field`）；boolean 值清洗為 `"true"/"false"/""`。

6. **prompt 改動**（`trans_novel/agents/prompts.py` 角色/術語 schema 與說明）：
   - 加 `ruby_sense_divergence` 欄位：`"ruby_sense_divergence":"當表記漢字義與讀音(ruby)義明顯無關或故意背叛時(当て字/欺瞞読み)填 true，否則省略/ false"`。
   - 最小增量，不動其他欄位語義。

7. **glossary 落點**（`seed_glossary` 建 `GlossaryTerm` 時）：
   - 若 `ruby_sense_divergence` 為 true 且 `reading` 非空：
     `note = "〔表記義≠讀音義〕" + (existing_note or "")`（不覆寫既有 note 實質內容，前綴標記）。
   - 描述性欄位，無長度上限（對齊 llm-output-preservation）。

8. **驗收（不寫 prompt 單測，靠回歸 + 手測）**：
   - 真書帶当て字章節：分析 evidence 含 `ruby_sense_divergence: true` 可取出；glossary note 含 `〔表記義≠讀音義〕` 可 grep。

## Review Gates

- **Gate A**：Chunk A 完成 + 單測綠 + `pytest` 現有 prepare/understand/glossary 不回歸 → 可合。
- **Gate B（使用者確認）**：Chunk B 改動 prompt 前，暫停請使用者 review（prompt 變動影響全書分析）。
  確認後再實作 5–8。

## 驗證指令

```
uv run pytest trans_novel/ingest trans_novel/agents trans_novel/glossary -q
uv run ruff check trans_novel/ingest/epub_reader.py trans_novel/agents/analyzer.py
```

## Rollback

- 全 additive，無 migration。`git revert` 對應 commit 即回退。
- glossary 已寫 reading/note 前綴不回滾但不影響舊版功能（舊版忽略未知 note 前綴）。
```

---

## 4. 原 research/ruby-recon.md（52 行）

原檔路徑：`.trellis/tasks/09-13-ruby-prepare-understand/research/ruby-recon.md`（重做前 52 行）

```markdown
# Research — ruby 注音抽取與語義陷阱感知 (09-13-ruby-prepare-understand)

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
```
