# Design — LLM 修正 POS/NER 閉環（v9 定稿，Oracle 審查修正）

> 對應 prd：同目錄 `prd.md`；完整設計軌跡：`research/pos-llm-fix-design.md`（v9）。
> 主上 2026-08-12 定案：① translator 直接吃 nlp 標注（選項 B）；
> ② by stance = --sentence + --paragraph 都要；③ low-confidence 出口
> （--show-low）。
> **Oracle 審查（2026-08-12，NO-GO → v9 修正）**：方向不推翻，落地契約閉合——
> ① confidence 不進 sidecar（V1 schema 不遷移），留 correction ledger；
> ② ledger = 唯一 SSOT，sidecar 是衍生投影（確定性重建），T06 生成 dict_tags
> 投影；③ fix 必帶 occurrence 定位（chapter/segment/token/from-match）；
> ④ prepare-nlp 只 filter kind=pos；⑤ ledger revision 消 LLM 重跑隨機；
> ⑥ 補真 HanLP + 真 provider smoke。詳細：research 檔 §0a。

## 1. 閉環資料流

```
prepare-nlp <input>
  HanLP tok/pos/ner → sidecar（state/<book>/nlp/ch{N}.nlp.json，現有 V1）
  → LLM 全書修正 POS（filter kind=pos）→ correction ledger pos.json
     （conf ≥ 門檻自動寫，低 confidence 留 ledger 帶 key）
  → translate（overlay 確定性重建 → translator 直接吃標注）
  → 主上 review ZH 譯文 → 發現錯
  → review-nlp [--chapter N | --sentence ch3-text17 | --paragraph P]
               [--confidence X] [--show-low]
  → 範圍內 LLM refine POS+NER → 高 conf 寫 ledger、低 conf 帶 key 留
  → translate 重譯 → 主上再看 → 收斂
```

**半自動定義**（沿 repo glossary conflicts + resolve 模式）：LLM fixer 全自動
跑；高 confidence 自動寫 ledger 不問主上；低 confidence 帶 confidence key 留
ledger，`--show-low` 列出轉主上檢視。

## 2. 產物契約（v9：ledger SSOT + sidecar 投影）

- **nlp sidecar**（現有，**V1 schema 不遷移**）：`state/<book>/nlp/ch{N}.nlp.json`，
  `{chapter, source_lang, analyzer_id, schema_version:1, source_digest,
  segments:[{index, tok[], pos[], ner[]}], lexical_evidence}`（runner.py:250-260）。
  **sidecar = 衍生投影（只讀）**，寫入者限兩類（Oracle review 2026-08-12
  閉合，與 research §3.2 / meta design / flow-diagrams 一致）：
  **HanLP runner 寫 raw baseline**（未套 ledger 的原始標注）與 **overlay**
  覆寫為 baseline + 已套用修正的確定性結果；任何其他路徑寫 sidecar 違約。
- **correction ledger**（新增，**唯一 SSOT**）：`state/<book>/nlp/pos.json`：
```json
{"schema_version": 1, "revision": 7, "entries": [
  {"target": "ペニス", "pos": "NR", "from": "NN",
   "occurrences": [{"chapter": 3, "segment": 17, "token": 5}],
   "scope": "global", "confidence": 0.97,
   "comment": "專名（器官），pos 應為 NR",
   "source": "prepare-nlp|review-nlp", "updated_at": "..."}]}
```
  `ner.json` 同構（`"ner": "B-ORG"`）。每條必帶：occurrences（chapter/segment/
  token；from-match 驗證，防錯位）、scope（global 升 T06 投影 / local 僅
  occurrence）、confidence + from + comment + source + updated_at（provenance）。
- **T06 投影**：從 ledger 生成 word→tag 純映射傳 HanLP dict_tags（ledger
  metadata 不能直接作 dict_tags，投影屬 T06）。
- **--show-low**：掃 **ledger** 中 confidence < 門檻條目（不掃 sidecar；
  sidecar 維持 V1 schema）。

## 3. 新模組 / 變更

### 3.1 `trans_novel/nlp/refine.py`（新，LLM 修正核心，prepare/review 共用）

- `class PosNerRefiner(Agent)`：`refine_chapter(chapter_data, kinds,
  confidence_upper)` → 建議清單 `[{"kind": pos|ner, "target", "from", "to",
  "occurrences", "scope", "comment", "confidence"}]`。
  - 輸入：source segments + HanLP pos/ner/tok + tagset 白名單提示；
  - **occurrence 必帶**（Oracle #3）：chapter/segment/token 定位；from-match
    驗證（現標注 == from 才套用，防錯位）；scope ∈ {global, local}；
  - `_ask_json(system, user, tier=refine_tier, key="fixes")` + 結構驗證
    （kind ∈ {pos,ner}、to/comment/confidence/occurrences 必填、
    confidence ∈ [0,1]；沿 reviewer.py:96-131 ReviewOutputError 模式）；
    失敗回退 → 空建議不中斷。
- `apply_fixes(sidecar_segments, fixes, ledger_pos, ledger_ner,
  confidence_upper) -> (applied, low_conf)`：
  - **prepare-nlp 呼叫時 kinds=["pos"]**（Oracle #4：prepare 只修 POS）；
    review-nlp 呼叫 kinds=["pos","ner"]；
  - 高 confidence → 寫 ledger（upsert + revision+1；同 target+occurrence
    衝突 → 高 confidence 勝、低者記 comment，同 store.py upsert_term 模式）；
  - 低 confidence → 留 ledger 帶 confidence key 不套用（--show-low 可掃）；
  - scope=global → 全域條目（T06 升投影）；scope=local → 僅列舉 occurrence。
- `apply_pos_ner_overlay(sidecar, ledger_pos, ledger_ner)`：**從 ledger 確定性
  重建** sidecar pos/ner 欄位（Oracle #5：消 LLM 重跑隨機；sidecar=投影，
  不寫 confidence——V1 schema 不遷移，Oracle #1）。
- prompts：`prompts.py` 加 `NER_POS_REFINE_SYSTEM/USER` Template + `_DEFAULTS`
  兩 key（prompts.py:33-73,503-537 模式）；tagset 白名單（CTB/npcmj）+ 回饋
  欄位；langprofile 注入（src_label 等）。

### 3.2 `trans_novel/cli.py` — `prepare-nlp` / `review-nlp` 命令

- `prepare_nlp(input, confidence: float|None=None)`：`_prepare_impl` 跑完
  HanLP sidecar 後 → 逐章 `PosNerRefiner.refine_chapter(kinds=["pos"])` →
  `apply_fixes`（confidence 缺省取 config.nlp.confidence_upper）。
- `review_nlp(input, chapter: int|None=None, sentence: str|None=None,
  paragraph: int|None=None, confidence: float|None=None, show_low:
  bool=False)`：
  - 範圍：--chapter N / --sentence `ch{N}-text{M}` / --paragraph P（章內
    text_segments 連續塊，沿 _pack_contiguous L2929；可組合）；--sentence
    解析沿 review_loop.py:751 segment.ref 格式；
  - --confidence X override config 門檻；
  - --show-low：掃 **ledger** 列 confidence < 門檻條目（COMMENT 機制）；
  - 流程：載入範圍 chapters → refine（kinds=["pos","ner"]）→ apply_fixes →
    印 diff（from → to + confidence + comment + occurrence）。
- 沿用 review 命令的 typer Option 模式（cli.py:576-608）。

### 3.3 `trans_novel/assemble/translator.py` + `prompts.py` + orchestrator

> **> 已移交 T09（08-12-translator-nlp-consume，2026-08-12 主上定案 A）**：
> 本節設計作為 T09 基底，translator 消費標注的實作/測試由 T09 承擔
> （T09 design §2.2-2.4）。本節保留決策軌跡（不刪），T03 不再實作。

- `Translator._call_batch` 加 `nlp_annotations: list[dict] | None = None`：
  **> 歷史設計標註（2026-08-12）**：`list[dict]` 為移交前早期設計，已由
  T09 design §2.2 定案改為 **render 後字串 `str | None`**（render 職責
  移 orchestrator、translator 純消費）。本行保留決策軌跡，**T03 不再定義
  此 API 簽名**；現行契約以 T09 design 為準。
  user prompt 加 `$nlp_annotations` 區塊（【專有名詞對照表】後、【前文譯文】
  前，沿 prompts.py:10 靜態→動態排列）；system 加規則：源文 NLP 標注
  （tok/pos/ner）是理解輔助——專名、器官、人名、地點按標注辨識，避免誤譯；
  標注與語境衝突以語境為準。
- `prompts.py`：`TRANSLATOR_SYSTEM` 加規則、`TRANSLATOR_USER` 加區塊；
  render 時 nlp_annotations None → 區塊省略（Template 條件占位或空字串）。
  **> 移交 T09 後 system 規則動態條件加入（見 T09 design §2.1 定案）。**
- `orchestrator.py:2963` `_process_batch`：翻譯前載入該章 sidecar
  （`runstore.load_nlp_chapter`），`apply_pos_ner_overlay`（讀 ledger）後傳
  translator `nlp_annotations=`；無 sidecar → None（原路退化）。
  **> 移交 T09：接線細節見 T09 design §2.4，T03 不實作。**

### 3.4 `trans_novel/nlp/ledger.py`（新，ledger SSOT）

- `load_ledger(path) -> dict`（缺檔 → 空 ledger `{schema_version:1,
  revision:0, entries:[]}`）；`upsert_entry(ledger, entry)`（revision+1、
  衝突裁定）；`list_low_confidence(ledger, threshold)`（--show-low 用）；
  `to_dict_tags_projection(ledger) -> dict[str,str]`（T06 投影，Oracle #2）。

### 3.5 `trans_novel/config.py` + config.yaml

- `NlpConfig`（config.py:172-184）擴充：
  `confidence_upper: float = 0.9`、`refine_tier: Tier = "strong"`、
  `refine_batch_size: int = 20`。
- `config.yaml` 加：
  ```yaml
  nlp:
    confidence_upper: 0.9
    refine_tier: strong
    refine_batch_size: 20
  ```

## 4. 不變的契約

| 契約 | 驗證 |
|---|---|
| glossary.db 是 SSOT | ledger 不觸 glossary store |
| **ledger 是修正 SSOT** | sidecar/投影皆衍生（確定性重建）|
| translator 對齊保證 | 等長數組 + 逐段兜底不破（translator.py:61-64,107-123）|
| 無 sidecar 退化 | nlp_annotations=None → 既有 translator 測試不破 |
| sidecar V1 schema 不遷移 | confidence/provenance 留 ledger，不寫 sidecar |
| Agent 契約 | _ask_json 失敗回退、stage 自動 |
| 冪等 | **兩層（Oracle review 2026-08-12）**：HanLP 層 sidecar digest 未變 → 跳過重標註（runstore.py:304 既有）；**LLM refine 層以 per-chapter refine provenance 判斷（非 digest）——既有有效 sidecar 未跑過 refine 仍須完成全書 LLM pass**；--force 強制重跑 refine |
| 字典 key 正規化 | 與 glossary matcher 同（NFKC+casefold）|

## 5. 檔案變更清單

| 檔案 | 動作 |
|---|---|
| `trans_novel/nlp/refine.py` | 新增（PosNerRefiner / apply_fixes / apply_pos_ner_overlay）|
| `trans_novel/nlp/ledger.py` | 新增（ledger SSOT：upsert/revision/conflict/low-conf/投影）|
| `trans_novel/agents/prompts.py` | 加 NER_POS_REFINE_SYSTEM/USER + _DEFAULTS（refine 用）；**translator nlp 區塊與規則 → T09 owns（見 T09 design §2.1）** |
| `trans_novel/cli.py` | 加 `prepare-nlp`（filter pos）/ `review-nlp`（pos+ner + 範圍 + --show-low）|
| `trans_novel/assemble/translator.py` | **→ T09 owns**（nlp_annotations 參數，T09 design §2.2；T03 不實作）|
| `trans_novel/pipeline/orchestrator.py` | **→ T09 owns**（overlay 後傳 translator，T09 design §2.4；T03 不實作）|
| `trans_novel/nlp/annotations.py` | **→ T09 owns**（render_source_annotations，T09 design §2.5）|
| `trans_novel/config.py` | NlpConfig 擴 three 欄位 |
| `config.yaml` | nlp 區塊加三 key |
| `tests/test_refine.py` | 新：refine 建議 / apply_fixes 高/低 conf / 衝突 / occurrence |
| `tests/test_ledger.py` | 新：upsert/revision/conflict/low-conf/投影 |
| `tests/test_overlay.py` | 新：apply_pos_ner_overlay 確定性重建 |
| `tests/test_translator_nlp.py` | **→ T09 owns**（T09 implement 步驟 5；T03 不建）|
| `tests/test_cli.py` | 擴：prepare-nlp / review-nlp 命令路徑 |
| `tests/test_nlp_real.py` | 擴：真 HanLP + 真 provider smoke（Oracle #6）|

## 6. 風險與緩解

- **LLM 修正品質不穩** → 高 confidence 門檻保守（0.9）；低 confidence 留
  ledger 不套用，主上 --show-low 檢視；失敗回退不中斷。
- **同詞異義誤覆寫** → occurrence 定位 + from-match 驗證（Oracle #3）；
  僅 scope=global 才升 T06 投影。
- **translator prompt 變長** → nlp 區塊僅每段 tok/pos/ner 壓縮格式
  （`0: ペニス/NR`，無 ner 時省略），批上限 refine_batch_size 控制。
- **sidecar 標注與語境衝突** → system 規則：以語境為準，不機械照搬。
- **LLM 重跑隨機漂移** → ledger revision + overlay 確定性重建（Oracle #5）。
- **多章一致性** → ledger 是跨章共享 SSOT，overlay 重建後全章一致；
  review-nlp 改 ledger → 重譯全章生效。