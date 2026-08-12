# prepare-nlp 命令家族設計（design.md）

> Meta task: 08-11-prepare-nlp-loop。本文件定義命令家族的架構、資料契約、與 8 個 child tasks（T01-T08，含 08-10 上游能力 + 08-11 命令層分解）的介面。v2 依 Oracle 審查修正（3 命令、雙 SSOT、lexicon 移出 nlp/、不清 glossary.db）。流程圖與狀態機見 `.trellis/spec/backend/flow-diagrams.md`（研究期 `research/flow-diagrams.md` 已併入 spec）。

## 1. 目的與邊界

**Why**：現行 `prepare --nlp` 單一入口、無法人工介入、無法迭代改善分詞品質。目標是給無 NLP 背景的主上一個「review → set → freeze → 重標註」的資料清洗循環，循環**只改善斷詞品質**（source lexicon），不碰翻譯對照（glossary.db）。

**What（3 命令）**：`prepare-nlp`（重標註）、`prepare-nlp-review`（LLM 候選）、`prepare-nlp-set`（人工確認 TSV）。

**核心模型（雙 SSOT，Oracle 定案）**：
- **SSOT #1 source lexicon**（`state/<book>/source-lexicon.tsv`）——原文側詞界/詞性，控制 NLP 分詞，可迭代
- **SSOT #2 glossary.db**（source→target 翻譯對照）——含人工 refine / seed / extractor 決策，**不可重建**，只由既有通道寫入
- **HanLP dictionary = 兩者的唯讀投影**（global 資產 ∪ per-book 凍結 lexicon）；nlp/ch*.json sidecar 才是可丟棄派生，每輪全量重建

**Not（Out of Scope）**：不訓練模型、不換引擎、LLM 不 patch nlp json、set/review 不產翻譯 target、translate 主流程不觸發 nlp、全書翻譯審校不動、EOS 句界不綁首版（child task 延後）。

## 2. 命令面設計

### 2.1 `prepare-nlp`（fork 自 `prepare --nlp`，cli.py:559）

- CLI：`trans-novel prepare-nlp <book> [--force]`
- **重建語意**：清空 `nlp/` → 以 dict 全量重標註；**glossary.db 只做錨點增量同步**（不清庫、不刪既有 target——Oracle P0-2 + 主上「只增不刪」定案）
- **glossary 錨點同步**（只增不刪，Oracle P0-2 + 主上定案；**唯一允許的 SSOT #2 寫入例外**——僅 frozen noun/person/honorific 的空 target 錨點，逐條守則，不得擴大）：凍結 set 的 noun/person/honorific 以 source-anchored 錨點（target 空）同步進 glossary.db，**逐條守則**（附圖 `.trellis/spec/backend/flow-diagrams.md` 圖 3b）：
  - existing 不存在 → insert 錨點（target 空）
  - existing.target 空 → merge（冪等）
  - **existing.target 非空 → SKIP**（★關鍵守則：否則空 target upsert 會走 conflict 分支把既有詞打成假衝突）
  - **守則由來（對抗性檢查軌跡）**：主上質疑「Still, i don't trust your flow can do it well」→ 以流程圖（`research/flow-diagrams.md` 圖 3b）對抗性自查 → **抓到錨點同步對「已有非空 target 詞」upsert 空 target 會誤入 conflict 分支的假衝突漏洞** → 加 SKIP 守則。教訓：主上不信任是有價值的對抗性訊號，畫圖讓隱藏路徑顯形。
  - `upsert_term` 天生保留語意（store.py:380-437）：新 source 才 insert、target 相同 unchanged、不同 conflict 保留舊值——**既有 extractor/人工 target 永不覆蓋、永不刪除，任何書（含已翻譯）可跑、冪等**。verb/adj 僅進 dict
- **dict 組裝**：global 資產（`assets/glossary/{lang}.json`，glossary-llm-loop 產物）∪ per-book 凍結 lexicon（`source-lexicon.tsv` confirmed/frozen）——**唯讀投影，per-book set 不回寫全域資產**
- **重建步驟**：
  1. 讀 frozen lexicon + global 資產 → 組裝 HanLP dictionary（C 通道，glossary-llm-loop spike 驗證通道）
  2. 清空 `nlp/` → 全章節重跑 `HanLPRunner.run_document`（含 dictionary）
  3. 寫入 sidecar（依 r18-resume-nlp 契約：schema_version + source digest + analyzer id）
  4. 凍結 set 的 noun/person/honorific → glossary.db 錨點增量同步（upsert_term，target 空；既有 target 全保留）
- **安全守則**：
  - `source-lexicon.tsv` 位於書根（**nlp/ 之外**）——永不被本命令刪除（Oracle P0-1 修正）
  - **兩個不可混稱的 digest 值**（Oracle review 2026-08-11 釐清）：
    - **T01 `source_digest`**（sidecar 欄位，runstore.py:37-52）＝ **source-only** SHA-256，僅驗證**源文**沒變。不得把 dict/analyzer 身份塞進它。
    - **`rebuild_fingerprint`**（T05/T06 設計值，`[設]`）＝ `hash(source_digest + analyzer_id + dict_identity)`，**只供 `prepare-nlp` 判斷是否重建**（dict 變了才重跑）。不寫入 sidecar、不污染 T01 契約。
  - 無 `--force` 且 `rebuild_fingerprint` 未變 → skip（冪等）；`--force` 強制重建
  - 沿用 `.run.lock` 跨進程鎖
- **與 r18-resume-nlp 介面（[定] 已落地）**：sidecar 契約（schema_version/source_digest/analyzer_id，`RunStore.nlp_chapter_is_valid` runstore.py:304-340 為單一校驗 SSOT）；舊 `aggregate` key 檔（無 schema_version）視為缺失重跑、不靜默注入。**注意**：T01 `source_digest` 僅驗源文；「dict 變了才重跑」由 `prepare-nlp` 自己的 `rebuild_fingerprint`（含 dict_identity）負責，不混入 T01 契約（見 §2.1 安全守則）。
- **與 nlp-config-params 介面**：模型選擇（token_mtl/token_eos/覆寫）讀 `config.yaml` `nlp:` 區段；無區段 = 現狀。**已落地（2026-08-12）**：固定策略寫死 code（`_MODELS` 預設表 + 白名單），config 只做開關/覆寫；EOS 載入/句界屬 T04（T02 只做選擇與校驗）。完整決策軌跡與主上原話見 T02 prd.md 高熵上下文段

### 2.2 `prepare-nlp-review`（fork 自 review 機制的**輕量版**）

- CLI：`trans-novel prepare-nlp-review <book> [--chapter N]`
- **與現行 review 的差異**：無「全書翻譯完成」gate；無 shadow overlay（不產 changes/patch）
- **輸入**：每章原文（`chapters/ch{N}.json` source segments）+ `nlp/ch{N}.nlp.json`（tok/pos/ner）
- **LLM 職責**（cheap tier，逐章）：判斷分詞/實體錯誤 → 候選 `{source, type, reason}`，type ∈ noun/person/honorific/verb/adj
  - 典型候選：被切散的詞（「クリトリ|ス」→ クリトリス）、人名（NER 漏抓）、敬稱附著、動詞/形容詞複合形
- **輸出**：
  - **SSOT 寫入**：候選合併入 `source-lexicon.tsv` 標記 `pending`（Q5=A；去重 by `source+type`，已 confirmed 跳過）
  - **取證另存（可丟棄）**：`nlp/review-<ts>/ch{N}.json` 保存 reason/章節/sidecar fingerprint——**reason 不進 TSV**（Oracle P2：TSV 保持三欄，取證是 review 元資料）
- **不寫回 nlp json**（無 patch 層）；freeze 後 review 合併被拒（提示先解凍）

### 2.3 `prepare-nlp-set`

- CLI：`trans-novel prepare-nlp-set <book> list|confirm|freeze|unfreeze [args]`
  - `list [--status pending|confirmed|all]`：顯示 source-lexicon.tsv
  - `confirm <source|--all> [--type T]`：pending → confirmed；`--remove` 刪條目
  - `freeze`：寫 `source-lexicon.frozen` 標記（一輪循環版本凍結）；`unfreeze` 解凍進下一輪（Oracle kill-list：非永久不可修改）
- **source-lexicon.tsv 契約**（每行一詞三欄，TAB 分隔）：
  ```
  source<TAB>type<TAB>status
  ```
  - `type` ∈ `noun|person|honorific|verb|adj`（**原文 segmentation override 提示，非翻譯契約、非 NER 保證**——Oracle P1 修正）
  - `status` ∈ `pending|confirmed`（freeze 後全表視為 confirmed）
  - 第一行可選 header；`#` 開頭為註解
  - 位置：`state/<book>/source-lexicon.tsv` + `state/<book>/source-lexicon.frozen`
- **CLI 文案防禦（Oracle 紅藍）**：所有輸出明定「confirm 只確認**原文詞界**；**不確認譯法**——翻譯對照走 `glossary refine/resolve/seed`」
- **永不直接寫 glossary.db**（治理合規 + Oracle P0-2）

## 3. 資料契約

| 契約 | 位置 | 格式 | owner |
|---|---|---|---|
| source-lexicon | `state/<book>/source-lexicon.tsv` + `.frozen` | TSV 3 欄（source/type/status） | 本 meta |
| nlp json | `state/<book>/nlp/ch{N}.nlp.json` | sidecar：schema_version + source_digest + analyzer_id + segments + lexical_evidence | 08-10-T01-r18-resume-nlp |
| review 取證 | `state/<book>/nlp/review-<ts>/ch{N}.json` | 候選 + reason + 章節 + fingerprint（可丟棄） | 本 meta |
| glossary.db | `state/<book>/glossary.db` | sqlite3 翻譯對照（**不可重建**；target mapping 僅既有通道寫；唯一例外 = `prepare-nlp` 空 target source-anchor 錨點） | 既有通道（extractor/refine/resolve/seed）+ prepare-nlp 錨點例外 |
| dict 資產 | `assets/glossary/{lang}.json` | `{"source": null}` 併集 | 08-10-T03-glossary-llm-loop（專屬寫入） |
| config nlp 區段 | `config.yaml` | token_mtl/token_eos + 模型覆寫 | 08-10-T02-nlp-config-params |

**dict 組裝優先序**（低→高覆寫）：global 資產 → per-book frozen lexicon。HanLP `_PIPE_CACHE` key 須含 dictionary 身份（glossary-llm-loop 已識別此污染風險）。

## 4. 資料流（一輪循環）

```
 ① prepare-nlp            → nlp/ch*.json（sidecar，可丟棄）
 ② prepare-nlp-review     LLM 逐章讀 → 候選合併入 source-lexicon.tsv (pending)；取證存 nlp/review-<ts>/
 ③ prepare-nlp-set        list → confirm → (repeat ②③)
 ④ prepare-nlp-set freeze → source-lexicon.frozen
 ⑤ prepare-nlp            清空 nlp/ → dict = 資產 ∪ 凍結 lexicon → 全量重標註（glossary.db 不動）
 ⑥（翻譯流程）extractor 從原文 LLM 抽 source→target 入 glossary.db（現狀不變）
```

## 5. 與 child tasks 的介面契約（8 個，2026-08-11 全數掛接）

> **拆分設計決策軌跡（geju/goudi 審查，2026-08-11）**：拆分時曾考慮引入 `to-spec` / `to-ticket` 外部 issue tracker——**否決（第一性：Trellis task 系統即 tracker，雙 tracker = SSOT 漂移）**。理由：本專案已以 `.trellis/tasks/` 為唯一任務 SSOT（prd/design/implement/jsonl + 依賴 DAG 全在此）；再掛外部 tracker 會產生「哪邊是權威」的同步成本與漂移風險，且本任務樹（1 meta + 8 child）規模不需外部工具。決策：**child 任務與依賴關係全寫在 `.trellis/tasks/` 內**，以 `task.py add-subtask` 掛接；meta 保留整合與最終審查所有權。

| Child | 提供 | meta 消費 | 依賴等級 |
|---|---|---|---|
| T01 08-10-r18-resume-nlp | nlp json sidecar 契約（[定]：schema_version/digest/analyzer id）+ 補跑語意 | prepare-nlp 寫入格式 + digest 重跑判斷 | **必等（已落地）** |
| T02 08-10-nlp-config-params | config.yaml `nlp:` 區段 | prepare-nlp 模型選擇/開關 | 必等（命令讀取） |
| T03 08-10-glossary-llm-loop | dump 資產（`assets/glossary/{lang}.json`）+ **C 通道 spike 證據**（注入實作屬 T06） | prepare-nlp dict 組裝（global 層） | **必等** |
| T04 08-10-nlp-sentence-split | HanLP EOS 句界能力 | 不綁首版；child 完成後可選整合 | 可延後 |
| T05 08-11-nlp-lexicon | source-lexicon.tsv 讀寫模組（TSV 3 欄/去重/freeze 標記）+ upsert_term「空 target 填充」契約小改 | 命令層共用地基（T06/T07/T08 全部消費） | **必等（命令層前置）** |
| T06 08-11-prepare-nlp-cmd | prepare-nlp 命令實作（重建+dict 組裝+**runner dictionary 注入 = C 通道落地**+錨點同步） | 本 meta 的 b/e 需求落地；**C 通道實作 owner** | 必等 T01/T02/T03/T05 |
| T07 08-11-prepare-nlp-set | prepare-nlp-set 命令（TSV list/confirm/freeze/unfreeze） | 本 meta 的 d 需求落地 | 必等 T05 |
| T08 08-11-prepare-nlp-review | prepare-nlp-review 命令（LLM 候選→pending） | 本 meta 的 c 需求落地 | 必等 T05 + T01 輸入格式 |

依賴順序（DAG，寫入各 child prd；Oracle review 2026-08-11：非硬序列，可並行者並行）：
- **可獨立並行**：T01、T02（無前置）、T03（無前置）、T05（無前置，命令層地基）
- **匯流點**：T06 必等 T01/T02/T03/T05；T07 必等 T05；T08 必等 T05 + T01（sidecar 輸入格式）
- T04（EOS 句界）可延後，不阻塞命令層
- 最終 meta 整合在 T06/T07/T08 完成後

## 6. 關鍵實作點與風險

1. **SSOT 位置**：source-lexicon.tsv 在書根（nlp/ 之外）；任何命令不得刪除（P0-1 修復）
2. **glossary 只增不刪**：錨點同步用 upsert_term 保留語意；**契約小改**——`upsert_term` 加「existing.target 為空 → 直接填充新 target、不記 conflict」（store.py:428 前加判斷；現有庫無空 target 條目 → 零影響，僅錨點受益）；extractor/refine/seed 行為不變（P0-2 修復）
3. **`_PIPE_CACHE` dictionary 污染**：cache key 含 dictionary identity
4. **舊 `aggregate` key 檔**：讀取視為缺失重跑（r18-resume-nlp 遷移策略）
5. **review 取證與 TSV 分離**：TSV 三欄 SSOT；reason/章節/fingerprint 存可丟棄 review-<ts>/；多章並行寫需原子寫 + lock
6. **freeze 語意**：一輪版本凍結，unfreeze 可解；凍結中 review 合併被拒
7. **LLM 輸出契約**：JSON schema 化 `{candidates:[{source,type,reason}]}`；`_ask_json` parse 失敗回退預設值（Agent 契約）

## 7. 相容性與遷移

- `prepare --nlp` 舊行為保留（不刪除），新命令並存；meta 完成後可選擇讓 `prepare --nlp` 走薄 wrapper
- 舊 `aggregate` key 檔不主動刪，讀取層視為缺失
- glossary.db 完全不受影響（無 schema 變更、無新寫入口）——既有 extractor/refine/seed 通道原樣

## 8. 回滾

- 所有寫入走既有原子寫（`write_json_atomic` / sqlite3 transaction）；source-lexicon.tsv + `.frozen` 為 SSOT，unfreeze/編輯即可回到上輪
- `nlp/` 與 review 取證為派生——重跑即恢復，無需備份
