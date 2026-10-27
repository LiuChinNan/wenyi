# PRD：glossary 約束分級第一刀——專名硬錨與描述性語義錨分離

## Why（背景與實測證據）

主上主張：glossary 條目被普遍標上「全書都要翻譯一致」式 note，但只有專名類（人名/設施/地名，約 30–40%）該硬性一致；多數條目是擬音・擬態・形容詞，應以文學性方式避免重複。

2026-10-28 實測裁決（sqlite3 直查 `state/*/glossary.db`，命令與輸出見當日對話）：

| 書庫 | active | 硬實體 type | 軟/描述 type | 純假名擬聲擬態 | subtype=onomatopoeia | note 含「一致」 | note 含「一致∪統一」 |
|---|---|---|---|---|---|---|---|
| 全人類…All | 1115 | 22.7% | 67.5% | 12.0% | 21.1% | 1.5% | 13.5% |
| ブラック勤め… | 1857 | — | — | 16.1% | — | — | 10.1% |
| 那些年（zh 源） | 4062 | — | — | 0 | — | — | **75.2%** |

- 「全書都要翻譯一致」非 code/config 字串（全仓 grep 零命中），全為 LLM 產出；「本批…與既有對照表一致」樣板經 extractor 回注入（`extractor.py:184` `note_max_len=24`）逐批传染。
- 結構缺陷（比 note 文字更本質）：
  - **P2 直接矛盾**：`prompts.py:57`（TARGET_ZH_TW_RULE）「專名**與 glossary target**…同一人物、**術語**全書一致，不得漂移」注入 9 個模板，全表硬鎖，與 `:270-276/:331-333/:418/:448-451/:499` 五處「描述性詞條以語義錨點可語境化」軟性條款雙重綁定。
  - **P1 SSOT 漂移面**：hard/soft 界線以自然語言在五處 prompt 複製，措辭各異。
  - **P4 渲染不分級**：`render_glossary`（`prompts.py:1581`）對 7 個消費端渲染同格式，人與擬態語無區分信號。
  - **P3 樣板源頭**：extractor note 規格明文允許「或統一理由」（`prompts.py:1190`）。

## What（需求）

- **R1**：目標語契約第 2 句（`TARGET_ZH_TW_RULE`）收窄為僅專名類硬錨；與五處既有軟性條款不再矛盾（五處本文不動）。
- **R2**：`GLOSSARY_EXTRACTOR_SYSTEM` note 規格移除「或統一理由」，新增硬規則：note 禁寫「全書/必須/統一/一致」式譯法約束句（約束由系統按類型注入，不靠 note 文字）。
- **R3**：`render_glossary` 依 type 派生 binding（rigid/anchor）分兩段渲染，區塊標題承擔分級語義；type→binding 映射函數與 type 白名單同址（`store.py`，遵守「單一來源，禁止第二份清單」契約）。

## 不做（out of scope）

- 不動 DB schema、不加 binding 欄位（binding 純派生）。
- 不清洗既有 note（1115/4062 條存量原樣保留）。
- ingestion 剝離閘（入庫時剝 note 樣板）、consistency QA 軟條目豁免、extractor 抽取門檻（擬聲擬態是否繼續收）→ 屬第二批，届时另立任務。
- 不動 `TARGET_ZH_TW_RULE` 其餘兩句；不重寫五處既有軟性條款。

## 範圍備註（執行期間回寫，2026-10-28）

- **追加 1 行修正（R1 同性質）**：`langprofile.py:89`（zh→zh-TW lang_guidance）「同一人物／**術語**全書一致」→「同一人物**所指**全書一致」。實作 lane 標記此處為第二處全表硬鎖句；與 R1 消除過度約束的目標同質，主觀測後以一行納入。無測試斷言依賴原句。
- **不動的「统一理由」**：`GLOSSARY_MERGE_SYSTEM`（`prompts.py:1381/:1385`）仍含「统一理由」——其語義是**合併裁決理由**（關聯資訊，經 `merge.py` note_append 入庫），非譯法一致性樣板，維持 R2 原範圍不動。
- **存量 note 仍注入**：既有 DB note（如「需全書統一」）照舊渲染進 prompt（本次不清洗，屬第二批 ingestion/存量剝離閘範圍）。

## Acceptance（可觀測驗收）

- **A1**：`uv run pytest -q` 全綠；render/契約受影響断言同批更新：`tests/test_glossary.py:580-668`、`tests/test_glossary_agents.py:1410-1441`、`tests/test_newfeatures.py:293`、`tests/test_consistency_budget.py:151`。
- **A2**：`render_glossary` 混合集 → 輸出含兩區塊標題且 rigid 段在前；只有單類 → 不出空段標題；空集 → `（暂无）` 不變；單行格式、去重、`note_max_len` 截斷語義不變。
- **A3**：`binding_of()` 為確定性純函數並有單元測試：全部 `TERM_TYPE_PRIMARY_ORDER` 型別 + 4 legacy 型別結果固定；白名單外/異常值落 anchor（safe default）。
- **A4**：`GLOSSARY_EXTRACTOR_SYSTEM` 不含「统一理由」子串；含 note 樣板禁令子串。
- **A5**（選做，人類執行、有 LLM 成本）：以 good_v13 基線書擬態語密集章重跑 1–2 批：reviewer terminology 誤報不升；譯文擬態語不被強迫同一措辭。

## Constraints

- ORCHESTRATION 硬約束：prompt 模板改動靠既有測試守衛，**不新增 prompt 專門測試檔**；`binding_of`/render 屬確定性邏輯，照常寫測試。
- 最小修改：只動 `store.py`（新增常量+函數）、`prompts.py`（3 處）、受影響測試斷言；無順手格式化。
- Git 硬門檻：不 commit；完成後 commit message 草稿寫入 `./git_commit_msg` 待主上批准。
- 既有行為兼容注記：渲染輸出 bytes 變更是**預期行為變更**，非 regression；與回滾點見 design.md。
