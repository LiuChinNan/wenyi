# prepare-nlp 命令家族設計（design.md）

> Meta task: 08-11-prepare-nlp-loop。
>
> **版本狀態（2026-08-12）：v9 CURRENT / v3 DEPRECATED**。
> 主上第三次方向糾正（完整軌跡見 `08-10-T03-glossary-llm-loop/research/pos-llm-fix-design.md`
> §0.3）後，本設計從 v3「3 命令 + 雙 SSOT（TSV lexicon + glossary.db）+ HanLP dict
> 注入重標註」改為 **v9「prepare-nlp / review-nlp 兩命令 + correction ledger 單一
> SSOT + overlay 重建 + translator 直接吃標注」**。v3 設計全文保留於
> **Appendix A（DEPRECATED）**，不刪決策軌跡。
>
> 流程圖與狀態機見 `.trellis/spec/backend/flow-diagrams.md`（研究期
> `research/flow-diagrams.md` 已併入 spec）。

## 1. 目的與邊界（v9）

**Why**：源文 POS/NER 標注錯（HanLP 對 R-18 語料不可信）→ 譯文錯。主上不懂 JA、
只看最終 ZH 譯文（C3）→ 需要「譯文錯誤 → 源文標注修正 → 重譯」回饋迴路。
**目標是讓 LLM 自動修正源文標注並讓 translator 直接吃修正後標注**，不是
「人工 review → set → freeze → dict 注入」的斷詞清洗循環（那是 v3，作廢）。

**What（2 命令 + translate 掛鉤）**：`prepare-nlp`（HanLP 標注 + LLM 自動修正 POS
寫 ledger）、`review-nlp`（範圍 refine POS/NER + confidence 覆蓋 + --show-low）、
`translate` 改為讀 overlay 後標注直接吃。

**核心模型（單一 SSOT，Oracle 審查定案）**：
- **correction ledger**（`state/<book>/nlp/pos.json` + `ner.json`）= **唯一 SSOT**
  ——帶 revision / occurrences / confidence / provenance
- **nlp sidecar**（`nlp/ch{N}.nlp.json`，V1 schema 不遷移）= **衍生投影（只讀）**
  ——寫入者限兩類（Oracle review 2026-08-12 閉合）：**HanLP runner**（寫 raw
  baseline：未套 ledger 的原始標注）與 **overlay**（覆寫為 baseline + 已套用
  修正的確定性結果）；任何其他路徑寫 sidecar 都是違約
- **dict_tags 投影**（T06 從 ledger 生成 word→tag 純映射）= HanLP 輔助投影，
  非修正主通道

**Not（Out of Scope）**：不訓練模型、不換引擎、LLM 不審譯文（C4）、ledger 不觸
glossary store、source-lexicon.tsv / prepare-nlp-set / freeze 不實作（v3 作廢）、
全書翻譯審校不動、EOS 句界不綁首版（--sentence 用現有 segment_ref）。

## 2. 命令面設計（v9）

### 2.1 `prepare-nlp <input> [--confidence X]`

- CLI：`trans-novel prepare-nlp <book> [--confidence X]`（fork 自 `prepare --nlp`，cli.py:559）
- **流程**：
  1. HanLP tok/pos/ner per chapter（現有 runner 邏輯，`HanLPRunner.run_document` runner.py:141-178，不改）
  2. LLM 修正 pass（全書，per chapter batch，**kinds=["pos"]**——Oracle #4；
     tier = config `refine_tier`；輸入 = source text + HanLP pos/ner + tok +
     tagset 白名單提示（CTB/npcmj）；輸出 = 修正建議 fixes[] 必帶 occurrence）：
     ```json
     {"fixes": [
       {"kind": "pos", "target": "ペニス", "from": "NN", "to": "NR",
        "occurrences": [{"chapter": 3, "segment": 17, "token": 5}],
        "scope": "global", "comment": "專名（器官）", "confidence": 0.97},
       {"kind": "pos", "target": "橋", "from": "NN", "to": "NR",
        "occurrences": [{"chapter": 1, "segment": 3, "token": 2}],
        "scope": "local", "comment": "此處為人名，僅本處", "confidence": 0.85}
     ]}
     ```
  3. 套用規則（全自動，C5）：
     - confidence ≥ 門檻（config `confidence_upper` 或 `--confidence`）→ 寫入
       ledger pos.json（upsert，revision+1；同 target+occurrence 衝突 → 高
       confidence 勝，低者記 comment）
     - confidence < 門檻 → 留 ledger 帶 key，**不套用**（`--show-low` 可掃，C6）
     - scope=global 且無歧義 → 全域條目（T06 升 dict_tags 投影）；scope=local
       → 僅列舉 occurrence 套用（Oracle #3）
  4. **overlay 重建**：`apply_pos_ner_overlay(sidecar, ledger_pos, ledger_ner)`
     從 ledger 確定性重建 sidecar 標注（Oracle #5）；lexical_evidence 重聚
     供 extractor 用（extractor 間接通道保留，雙通道皆吃新標注）
  5. 冪等（Oracle review 2026-08-12 修正——**digest skip ≠ LLM refine 已跑**）：
     - HanLP 標注層：sidecar digest 未變 → 跳過該章重標註（runstore.py:304 既有模式）
     - **LLM refine 層：以 per-chapter refine provenance 判斷**（ledger 記錄該章
       已 refine 的 revision + 章指紋），不是 sidecar digest——既有有效 sidecar
       （如 `prepare --nlp` 產出、未跑過 refine）digest 不變仍須完成全書 LLM pass；
       `--force` 強制重跑 refine
- **安全守則**：
  - **兩個不可混稱的 digest 值**（Oracle review 2026-08-11 釐清，v9 沿用）：
    - **T01 `source_digest`**（sidecar 欄位，runstore.py:37-52）＝ source-only
      SHA-256，僅驗證**源文**沒變。
    - **`rebuild_fingerprint`**＝ `hash(source_digest + analyzer_id + dict_identity)`，
      只供判斷「dict 變了才重跑」。v9：ledger 變更偵測由其 `revision` 承擔
      （overlay 重跑條件 = ledger revision 變 or sidecar digest 變）。
  - 沿用 `.run.lock` 跨進程鎖
- **與 r18-resume-nlp 介面（[定] 已落地）**：sidecar 契約
  （schema_version/source_digest/analyzer_id，`RunStore.nlp_chapter_is_valid`
  runstore.py:304-340 為單一校驗 SSOT）；舊 `aggregate` key 檔視為缺失重跑。
- **與 nlp-config-params 介面**：模型選擇（token_mtl/token_eos/覆寫）讀
  `config.yaml` `nlp:` 區段；無區段 = 現狀（已落地 2026-08-12）。v9 另需
  `confidence_upper` / `refine_tier` / `refine_batch_size` 三 key（T03 擴充）。

### 2.2 `review-nlp <input> [--chapter N] [--sentence S] [--paragraph P] [--confidence X] [--show-low]`

- CLI：`trans-novel review-nlp <book> [--chapter N] [--sentence S] [--paragraph P] [--confidence X] [--show-low]`
- **範圍（可組合，缺省 = 全書）**（定案 1A+1B）：
  - `--chapter N` 單章
  - `--sentence S` 單句（segment_ref `ch{N}-text{M}`，沿 review_loop.py:751
    segment.ref——現有標注即有，不綁 EOS）
  - `--paragraph P` 段落（章內 text_segments 連續塊，沿 _pack_contiguous
    L2929 包裝；CLI 顯示段落序）
    > **Oracle review 2026-08-12 修正（心智模型防漂移）**：`--paragraph P`
    > 指「章內第 P 個**連續塊**（text_segments 依序包進 token 上限的批次）」，
    > **不是自然段**——`_pack_contiguous` 是字數驅動的批處理（L2929），與
    > 源文的自然段邊界無關。為避免使用者/未來 AI 誤把 batch 當自然段：
    > ① CLI 文案用「塊 (chunk)」不稱「段」，顯示「第 P 塊 / 共 N 塊（按 token
    > 上限分批）」；② 若有穩定自然段資訊（如源文空行分隔），後續版本可升級為
    > 真自然段映射（T04 EOS 之後的候選），首版以批次語義為準。
- **`--confidence X`** 覆蓋 config 門檻；**`--show-low`** 掃 ledger 列
  confidence < 門檻條目（COMMENT 機制，同 glossary conflicts → resolve）
- **流程**：載入範圍 chapters（+ sidecar）→ LLM refine（**kinds=["pos","ner"]**，
  主上規格本就如此）→ apply_fixes（同 §2.1 套用規則）→ 印 diff
  （from → to + confidence + comment + occurrence）
- **與現行 review 的差異**：無「全書翻譯完成」gate、無 shadow overlay
  （不產 changes/patch）、不審譯文（C4）——只 refine 源文標注

### 2.3 translate 吃標注（定案 B：translator 直接吃 nlp）

- 通道：`prepare-nlp`/`review-nlp` → ledger 修正 → **確定性 overlay 重建
  sidecar** → `translate` 時 orchestrator 從 sidecar 讀標注 → 傳 translator。
- translator 改動（assemble/translator.py）：
  - `_call_batch` 加 `nlp_annotations: list[dict] | None = None`；
  - user prompt 加 `$nlp_annotations` 區塊（【專有名詞對照表】後、【前文
    譯文】前，沿 prompts.py:10 靜態→動態排列）；
  - system 加規則：源文 NLP 標注（tok/pos/ner）是理解輔助——專名、器官、
    人名、地點等按標注辨識，避免因詞義多義/分詞分歧誤譯；標注與語境衝突
    時以語境為準，不機械照搬。
- orchestrator 改動：翻譯步驟載入 overlay 後標注（無 sidecar → None 原路
  退化，向後相容）。

## 3. 資料契約（v9）

| 契約 | 位置 | 格式 | owner |
|---|---|---|---|
| **correction ledger（SSOT）** | `state/<book>/nlp/pos.json` + `ner.json` | JSON：`{schema_version:1, revision:N, entries:[{target, pos|ner, from, occurrences[{chapter,segment,token}], scope(global|local), confidence, comment, source, updated_at}]}` | T03（資料層 T05）|
| nlp sidecar（投影） | `state/<book>/nlp/ch{N}.nlp.json` | V1：schema_version + source_digest + analyzer_id + segments + lexical_evidence（**不遷移、不寫 confidence**） | T01（[定]）+ overlay 重建（T03/T06）|
| dict_tags 投影 | 運行期傳 HanLP（不落盤） | `word→tag` 純映射（由 ledger 生成） | T06 |
| config nlp 區段 | `config.yaml` | token_mtl/token_eos/覆寫（T02 已落地）+ confidence_upper/refine_tier/refine_batch_size（T03） | T02 + T03 |
| glossary.db | `state/<book>/glossary.db` | sqlite3 翻譯對照（SSOT；**ledger 不觸**） | 既有通道（extractor/refine/resolve/seed）|

**ledger 條目必帶（Oracle #3/#1）**：`occurrences`（chapter/segment/token 定位 +
from-match 驗證——現標注 == from 才套用，防錯位）；`scope`（global 全書一致升
dict_tags 投影 / local 僅列舉 occurrence）；`confidence` + `from` + `comment` +
`source` + `updated_at`（provenance）。**--show-low 掃 ledger**（sidecar 不寫
confidence）。

## 4. 資料流（v9 一輪循環）

```
 ① prepare-nlp             HanLP 標注 → LLM 修正 POS（kind=pos）→ ledger pos.json
                            → overlay 重建 sidecar（確定性）
 ② translate               讀 overlay 後 sidecar 標注 → translator 直接吃
 ③ 主上讀 ZH 譯文，發現錯
 ④ review-nlp [範圍]        refine POS+NER → apply_fixes → ledger revision+1
                            → overlay 重建 → 印 diff
 ⑤ translate                重譯 → 主上再看
 ⑥ 收斂                     （§3.6 research 收斂準則：譯文對 / revision 無變化 /
                            連續 2 輪同建議仍不滿意 → 主上人工裁定）
```

## 5. 與 child tasks 的介面契約（v9 映射，2026-08-12）

> **拆分設計決策軌跡（geju/goudi 審查，2026-08-11）**：拆分時曾考慮引入
> `to-spec` / `to-ticket` 外部 issue tracker——**否決（第一性：Trellis task 系統
> 即 tracker，雙 tracker = SSOT 漂移）**。理由：本專案已以 `.trellis/tasks/` 為
> 唯一任務 SSOT（prd/design/implement/jsonl + 依賴 DAG 全在此）；再掛外部 tracker
> 會產生「哪邊是權威」的同步成本與漂移風險。決策：child 任務與依賴關係全寫在
> `.trellis/tasks/` 內，meta 保留整合與最終審查所有權。

| Child | 提供 | meta 消費 | v9 狀態 |
|---|---|---|---|
| T01 08-10-r18-resume-nlp | nlp sidecar 契約（[定]：schema_version/digest/analyzer id）+ 補跑語意 | overlay 重建的基底格式 + digest 冪等判斷 | **必等（已落地，不變）** |
| T02 08-10-nlp-config-params | config.yaml `nlp:` 區段（token_mtl/token_eos/覆寫） | prepare-nlp 模型選擇 | 必等（已落地）|
| T03 08-10-glossary-llm-loop | ★ **correction ledger + LLM 修正 POS/NER + overlay 重建 + translator 吃標注**（v9 主體） | 本 meta 全部核心 | **必等（in_progress）** |
| T04 08-10-nlp-sentence-split | HanLP EOS 句界能力 | 不綁首版；`--sentence` 用現有 segment_ref | 可延後 |
| T05 08-11-nlp-lexicon | ★ RE-SCOPE：**correction ledger 資料層模組**（pos.json/ner.json 讀寫/upsert/revision/confidence/原子寫） | 命令層共用地基（T06/T08 消費） | 必等（命令層前置）|
| T06 08-11-prepare-nlp-cmd | ★ RE-SCOPE：**prepare-nlp 命令**（HanLP + LLM pos 修正 + ledger 寫入 + overlay 重建 + dict_tags 投影） | 本 meta 的 b 需求落地 | 必等 T01/T02/T03/T05 |
| T07 08-11-prepare-nlp-set | ✗ **DEPRECATED**：TSV set 命令不實作（v9 無人工 set；低 confidence 走 review-nlp --show-low） | — | 作廢 |
| T08 08-11-prepare-nlp-review | ★ RE-SCOPE：**review-nlp 命令**（pos+ner refine + 範圍 + --confidence 覆蓋 + --show-low） | 本 meta 的 c 需求落地 | 必等 T05 + T01 |

依賴順序（DAG，寫入各 child prd）：
- **可獨立並行**：T01、T02（無前置）、T03（無前置）、T05（無前置，命令層地基）
- **匯流點**：T06 必等 T01/T02/T03/T05；T08 必等 T05 + T01（sidecar 輸入格式）
- T04（EOS 句界）可延後，不阻塞命令層；T07 不實作
- 最終 meta 整合在 T06/T08 完成後

## 6. 關鍵實作點與風險（v9）

1. **SSOT 唯一性**：ledger 是修正 SSOT；sidecar / dict_tags 投影皆衍生
   （確定性重建）。任何「直接改 sidecar」的路徑都是違約（Oracle geju：三份可寫
   真相是錯誤目標）
2. **occurrence 定位 + from-match**：fix 套用前驗證現標注 == from，防錯位
   （Oracle #3）；僅 scope=global 升 dict_tags 投影
3. **LLM 重跑隨機漂移**：ledger revision + overlay 確定性重建（Oracle #5）；
   同 target+occurrence 衝突 → 高 confidence 勝，低者記 comment
4. **confidence 門檻**：config `confidence_upper` default 0.9；`--confidence` 覆蓋；
   低 confidence 留 ledger 不套用（--show-low 掃描）
5. **translator prompt 變長**：nlp 區塊僅每段 tok/pos/ner 壓縮格式
   （`0: ペニス/NR`，無 ner 時省略），批上限 `refine_batch_size` 控制
6. **`_PIPE_CACHE` dictionary 污染**（若 dict_tags 投影注入）：cache key 含
   dictionary 身份（glossary-llm-loop spike 已識別）
7. **LLM 輸出契約**：JSON schema 化 `{fixes:[{kind,target,from,to,occurrences,scope,comment,confidence}]}`；
   `_ask_json` parse 失敗回退預設值（Agent 契約，不中斷）
8. **舊 `aggregate` key 檔**：讀取視為缺失重跑（r18-resume-nlp 遷移策略）

## 7. 相容性與遷移（v9）

- `prepare --nlp` 舊行為保留（不刪除），`prepare-nlp` 新命令並存
- sidecar V1 schema 不遷移（confidence/provenance 留 ledger）；舊 `aggregate`
  key 檔不主動刪，讀取層視為缺失
- **translator 向後相容**：無 sidecar / nlp_annotations=None → 既有 translator
  測試不破（對齊保證等長數組 + 逐段兜底不變，translator.py:61-64,107-123）
- glossary.db 完全不受影響（無 schema 變更、無新寫入口）——v3 的「錨點增量
  同步」整條取消（見 Appendix A）

## 8. 回滾（v9）

- 所有寫入走既有原子寫（`write_json_atomic` / sqlite3 transaction）
- ledger = SSOT：誤套用 → 編輯 ledger 條目（或降 confidence）→ 重跑 overlay
  重建即恢復；`nlp/` sidecar 為投影——重跑即恢復，無需備份
- 翻譯無標注退化：`nlp_annotations=None` 原路，不影響既有書

---

## Appendix A（DEPRECATED，2026-08-12）：v3 設計全文

> **本附錄為 v3 設計完整保留（決策軌跡，不刪）**。v3 已於 2026-08-12 作廢
> （主上第三次方向糾正），被 v9（本文檔主體）取代。**任何未來 AI session 讀到
> 本附錄時必須知道：這是歷史設計，不是現行設計**。
> v3 作廢原因一句話：主上要的是「LLM 自動修正標注 + translator 直接吃」，
> 不是「人工 review → set → freeze → dict 注入重標註」的資料清理循環。
> v3 完整命令/契約/流程細節見各 child prd.md 的 DEPRECATED appendix。

### v3 目的與邊界

**Why**：現行 `prepare --nlp` 單一入口、無法人工介入、無法迭代改善分詞品質。
目標是給無 NLP 背景的主上一個「review → set → freeze → 重標註」的資料清洗循環，
循環**只改善斷詞品質**（source lexicon），不碰翻譯對照（glossary.db）。

**What（3 命令）**：`prepare-nlp`（重標註）、`prepare-nlp-review`（LLM 候選）、
`prepare-nlp-set`（人工確認 TSV）。

**核心模型（雙 SSOT，Oracle 定案）**：
- **SSOT #1 source lexicon**（`state/<book>/source-lexicon.tsv`）——原文側詞界/詞性
- **SSOT #2 glossary.db**（source→target 翻譯對照）——**不可重建**
- **HanLP dictionary = 兩者的唯讀投影**；nlp/ch*.json sidecar 是可丟棄派生

### v3 命令面

- **2.1 `prepare-nlp <book> [--force]`**：重建語意（清空 nlp/ 全量重標註 +
  glossary.db 錨點增量同步，逐條守則：不存在 insert / target 空 merge /
  target 非空 SKIP）；dict 組裝 = global 資產 ∪ per-book 凍結 lexicon
  （唯讀投影，per-book set 不回寫全域資產）；`rebuild_fingerprint` 判斷重跑
- **2.2 `prepare-nlp-review <book> [--chapter N]`**：LLM（cheap tier）逐章讀
  nlp json → 候選 `{source, type, reason}`（type ∈ noun/person/honorific/verb/adj）
  合併入 source-lexicon.tsv 標 pending；取證存 nlp/review-<ts>/；不寫回 json
- **2.3 `prepare-nlp-set`**：`list|confirm|freeze|unfreeze`；TSV 3 欄
  `source<TAB>type<TAB>status`；freeze 後全表視為 confirmed；永不直接寫 glossary.db

### v3 資料契約

| 契約 | 位置 | 格式 | owner |
|---|---|---|---|
| source-lexicon | `state/<book>/source-lexicon.tsv` + `.frozen` | TSV 3 欄 | 本 meta |
| nlp json | `state/<book>/nlp/ch{N}.nlp.json` | sidecar（v9 沿用） | T01 |
| review 取證 | `state/<book>/nlp/review-<ts>/ch{N}.json` | 候選 + reason + 章節 + fingerprint | 本 meta |
| glossary.db | `state/<book>/glossary.db` | sqlite3（不可重建；錨點例外） | 既有通道 + prepare-nlp 錨點 |
| dict 資產 | `assets/glossary/{lang}.json` | `{"source": null}` 併集 | T03（v9 已 re-scope）|
| config nlp 區段 | `config.yaml` | token_mtl/token_eos + 覆寫 | T02 |

### v3 資料流（一輪循環）

```
 ① prepare-nlp            → nlp/ch*.json（sidecar）
 ② prepare-nlp-review     LLM 逐章讀 → 候選合併入 source-lexicon.tsv (pending)
 ③ prepare-nlp-set        list → confirm → (repeat ②③)
 ④ prepare-nlp-set freeze → source-lexicon.frozen
 ⑤ prepare-nlp            清空 nlp/ → dict = 資產 ∪ 凍結 lexicon → 全量重標註
 ⑥（翻譯流程）extractor 從原文 LLM 抽 source→target 入 glossary.db（現狀不變）
```

### v3 與 child tasks 介面（8 個）

> T01（sidecar 契約）、T02（config nlp 區段）、T03（dump 資產 + C 通道 spike）、
> T04（EOS 句界）、T05（source-lexicon.tsv 模組 + upsert_term 契約小改）、
> T06（prepare-nlp 命令：重建 + dict 組裝 + runner dictionary 注入 + 錨點同步）、
> T07（prepare-nlp-set）、T08（prepare-nlp-review）——完整表格見 2026-08-11
> 版本（git history）。v9 映射見本文檔 §5。

### v3 關鍵實作點與風險

1. SSOT 位置：source-lexicon.tsv 在書根（nlp/ 之外）；任何命令不得刪除
2. glossary 只增不刪：錨點同步用 upsert_term；契約小改「existing.target 空 →
   直接填充不記 conflict」（store.py:428 前加判斷）
3. `_PIPE_CACHE` dictionary 污染：cache key 含 dictionary identity
4. 舊 `aggregate` key 檔：視為缺失重跑
5. review 取證與 TSV 分離：TSV 三欄 SSOT；reason 存 review-<ts>/
6. freeze 語意：一輪版本凍結，unfreeze 可解
7. LLM 輸出契約：`{candidates:[{source,type,reason}]}`；`_ask_json` 回退

### v3 相容性與回滾

- `prepare --nlp` 舊行為保留；舊 `aggregate` key 檔不主動刪
- glossary.db 完全不受影響；source-lexicon.tsv + `.frozen` 為 SSOT，
  unfreeze/編輯即可回到上輪；nlp/ 與 review 取證為派生——重跑即恢復
