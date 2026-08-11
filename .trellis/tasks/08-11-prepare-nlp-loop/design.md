# prepare-nlp 命令家族設計（design.md）

> Meta task: 08-11-prepare-nlp-loop。本文件定義命令家族的架構、資料契約、與 08-10 child tasks 的介面。v2 依 Oracle 審查修正（3 命令、雙 SSOT、lexicon 移出 nlp/、不清 glossary.db）。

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
- **glossary 錨點同步**（只增不刪，Oracle P0-2 + 主上定案）：凍結 set 的 noun/person/honorific 以 source-anchored 錨點（target 空）同步進 glossary.db，**逐條守則**（附圖 research/flow-diagrams.md 圖 3b）：
  - existing 不存在 → insert 錨點（target 空）
  - existing.target 空 → merge（冪等）
  - **existing.target 非空 → SKIP**（★關鍵守則：否則空 target upsert 會走 conflict 分支把既有詞打成假衝突）
  - `upsert_term` 天生保留語意（store.py:380-437）：新 source 才 insert、target 相同 unchanged、不同 conflict 保留舊值——**既有 extractor/人工 target 永不覆蓋、永不刪除，任何書（含已翻譯）可跑、冪等**。verb/adj 僅進 dict
- **dict 組裝**：global 資產（`assets/glossary/{lang}.json`，glossary-llm-loop 產物）∪ per-book 凍結 lexicon（`source-lexicon.tsv` confirmed/frozen）——**唯讀投影，per-book set 不回寫全域資產**
- **重建步驟**：
  1. 讀 frozen lexicon + global 資產 → 組裝 HanLP dictionary（C 通道，glossary-llm-loop spike 驗證通道）
  2. 清空 `nlp/` → 全章節重跑 `HanLPRunner.run_document`（含 dictionary）
  3. 寫入 sidecar（依 r18-resume-nlp 契約：schema_version + source digest + analyzer id）
  4. 凍結 set 的 noun/person/honorific → glossary.db 錨點增量同步（upsert_term，target 空；既有 target 全保留）
- **安全守則**：
  - `source-lexicon.tsv` 位於書根（**nlp/ 之外**）——永不被本命令刪除（Oracle P0-1 修正）
  - 無 `--force` 時若 `nlp/` 已有 sidecar 且 digest 未變 → skip（冪等）；`--force` 強制重建
  - 沿用 `.run.lock` 跨進程鎖
- **與 r18-resume-nlp 介面**：sidecar 契約 + digest 驅動「dictionary 變了才重跑」；舊 `aggregate` key 檔視為缺失重跑
- **與 nlp-config-params 介面**：模型選擇（token_mtl/token_eos/覆寫）讀 `config.yaml` `nlp:` 區段；無區段 = 現狀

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
| glossary.db | `state/<book>/glossary.db` | sqlite3 翻譯對照（**不可重建**） | 既有通道（extractor/refine/resolve/seed） |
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

## 5. 與 child tasks 的介面契約

| Child | 提供 | meta 消費 | 依賴等級 |
|---|---|---|---|
| 08-10-T01-r18-resume-nlp | nlp json sidecar 契約（schema_version/digest/analyzer id）+ 補跑語意 | prepare-nlp 寫入格式 + digest 重跑判斷 | **必等** |
| 08-10-T03-glossary-llm-loop | dump 資產 + HanLP dictionary C 通道 | prepare-nlp dict 組裝（global 層） | **必等** |
| 08-10-T02-nlp-config-params | config.yaml `nlp:` 區段 | prepare-nlp 模型選擇/開關 | 必等（命令讀取） |
| 08-10-T04-nlp-sentence-split | HanLP EOS 句界能力 | 不綁首版；child 完成後可選整合 | 可延後 |

依賴順序（寫入各 child prd）：r18-resume-nlp → nlp-config-params → glossary-llm-loop →（sentence-split 可延後）→ 本 meta 命令層。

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
