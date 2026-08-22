# Design — 逐章角色/術語證據分層歸併與穩定重跑

## 現況（實證）

- `_prepare_locked` → `Analyzer.analyze`(strong) 產書級 `analysis.json`（rich 聖經 seed）+ `seed_glossary`(provisional)。
- `_build_understanding`（orchestrator.py:1218）：
  - `_map_chapter_evidence`（:1283）**並行**（ThreadPoolExecutor, prescan_concurrency）逐章 `analyze_chapter`(cheap) → `chapter.meta["chapter_analysis"]`。
  - `_reduce_chapter_evidence`（:1356）純 Python first-wins 合併 → **無條件覆寫** `analysis["characters"]/["terms"]`（:1249-1251）。
- 逐章 prompt（prompts.py:408）「每欄都填，無法分析寫『不明』」。
- `RunStore`：`analysis.json` 讀寫（:359-365）、`save_chapter`、`write_json_atomic`。
- 翻譯循序，已用 `relevant_terms`（glossary.db identity）注入（:2157-2162, :2241）。

## 目標模型

```
prepare_for_translation
├─ Phase 1 抽樣熱身（不變）：analyze(strong) → analysis.json rich seed + glossary provisional
├─ Phase 2 逐章 map（改循序，全回饋）：
│    for ci in 章序:
│      acc = pure_python_reduce(character.json, term.json)   # 已累積 merged，丟「不明」/空值
│      evidence = analyze_chapter(src, book_brief + acc)     # cheap，全 rich
│      character.json[ci] = evidence.characters              # 暫存累積
│      term.json[ci] = evidence.terms
│      原子寫 + digest 更新
├─ Phase 3 終局 LLM 歸併（一次，digest 驅動，逐角色）：
│    if digest(acc_all + 抽樣) != analysis.characters_digest:
│       for source in 角色: merged = llm_merge_character(抽樣entry, 該角色全部章證據)
│       analysis.characters = merged; analysis.characters_digest = 新 digest
│    terms 純 Python reduce（無 LLM）
│    seed_glossary(final=True)
├─ Phase 4 翻譯（循序、不變）：注入 analysis rich 聖經 + terms 當 side-info
```

## 資料檔案

- `character.json`：書級逐章暫存。結構 `{"<ch_idx>": [ {逐章角色證據} ]}`。逐章 keyed → 支援 per-source digest 與受影響角色重 merge。
- `term.json`：同上，存術語。
- `analysis.json`：最終 rich 聖經（characters/terms）+ digest 欄位。**不拆 schema version**。
- digest 欄位：`analysis["characters_digest"]` = `{"<source>": hash}`（逐 source）、`analysis["terms_digest"]` = 全體 hash。

## 變更清單

### 1. `trans_novel/pipeline/runstore.py` — 新增 character.json/term.json 存取
- `character_path` / `term_path`（同 `analysis_path` 目錄）。
- `save_character_evidence(ci, chars)` / `load_character_evidence()` / 同理 terms。
- 全走 `write_json_atomic`。

### 2. `trans_novel/pipeline/orchestrator.py`
- `_map_chapter_evidence` 移除 `ThreadPoolExecutor`，改**循序**迴圈（Q1=A，無並行）。
- 每章分析輸入：`book_brief + accumulated merged {character/term}`（純 Python derive，丟「不明」/空值）。
- 每章完：evidence 併入 `character.json`/`term.json`（暫存），原子寫。
- 新增純 Python `_accumulate_evidence(character.json, term.json)`：回饋用累積 merged（first-wins identity、rich 欄位收集非「不明」值、丟空）。
- 終局：`_finalize_bible()` —— digest 比對 → 逐角色 LLM merge（岔路1B）→ 寫回 analysis.json + digest；terms 純 Python reduce。
- `_reduce_chapter_evidence` 改為讀暫存檔，或併入累積邏輯。

### 3. `trans_novel/agents/analyzer.py`
- 新增 `merge_character_bible(sampling_entry, chapter_evidence, ...)`：逐角色 strong LLM 高熵歸併。
- `analyze_chapter` 輸入增加累積 merged 情境（book_brief + acc）。
- 「不明」預濾波純函數：丟「不明」/空值（遞迴巢狀）。

### 4. `trans_novel/agents/prompts.py`
- `analyzer_chapter_user` 增加累積 merged {character/term} 槽位。
- 新增 `merge_character_system/user`：逐角色歸併 prompt，要求「『不明』視為 absence，優先保留抽樣/任一章有值者；high-entropy 融合跨章證據」。

### 5. 翻譯 rich 注入
- 翻譯 prompt 組裝處（:2385-2568 一帶）注入 `analysis.characters`（rich：age/sexual cues/illustrate_reference/note）+ terms 當 side-info。

### 6. 事件日誌
- `character_evidence_saved`、`bible_finalized`、`bible_merge_skipped`（digest 命中）。

## 相容性 / 遷移

- 老 `analysis.json` 角色可能已含「不明」——重跑時以抽樣 + 新逐章證據重新歸併自癒。
- 老章節無 `chapter_analysis` → 循序補跑（冪等）。
- digest 欄位缺失 → 視為 stale → 重 merge 一次後寫入。
- 既有 `08-20` 的 `meta["chapter_analysis"]` 欄位保留為逐章證據來源，或遷移至 `character.json`/`term.json`。

## 成本

- 循序 map：N 章 × 1 cheap（無並行，速度下降，Q1 決策）。
- 終局：逐角色 strong 一次（M 角色 × 1）；terms 零 LLM。
- 重跑（證據不變）：零 LLM（digest 命中）。
- 證據變更：只重 merge 受影響角色。

## 不做（Cut）

- 不拆 schema version（主上定案）。
- 不做 map 並行（Q1=A 定案；後續可另議）。
- 不做 style 二次 strong reduce（style SSOT 維持抽樣 strong）。
- 不做實體解析（source 字串歸一化即可）。
- 不引入新 config 面（沿用 `book_understanding` + `prescan_concurrency` 設為 1 或忽略）。

## 風險 / 回滾

- 逐角色 LLM merge 失敗 → 回退該角色抽樣 entry（不中斷）。
- digest 機制 bug → 重跑可能多跑一次 merge（成本，不壞資料）；原子寫保證不半寫。
- 回滾點：保留 `08-20` 純 Python merge 路徑可切回。
