# prepare-nlp 命令家族 — 流程圖與狀態機（backend spec）

> 供深入檢視設計。所有圖為 ASCII 流程圖/狀態機。
>
> **版本狀態（2026-08-12）：v12 CURRENT / v9-v11 DEPRECATED**。v12 = v11 + 主上
> 定案 A：v10 實作被 Oracle 裁 NO-GO、主上推翻「ledger+overlay 覆寫 sidecar」
> 整組設計。v12 三處硬改：**sidecar = 只讀 raw** / **corrections.json 單檔合一
> （POS+NER 帶 kind）** / **overlay = 消費端（translate）即時純函數不落盤**。
> 完整軌跡見 `08-10-T03-glossary-llm-loop/research/pos-llm-fix-design.md`（§8 v12）。
> v3/v9/v10 圖全部保留於 **Appendix A（DEPRECATED）**，不刪決策軌跡。
>
> **契約狀態標記**：`[定]` = 已定型契約（r18-resume-nlp / nlp-config-params /
> T03 v12 落地）；`[設]` = 設計中（未落地，owner 見對應任務）。
>
> 證據錨點：runner.py:141-178（run_document）、runstore.py:304-340
> （nlp_chapter_is_valid）、review_loop.py:751（segment.ref）、orchestrator.py:2929
> （_pack_contiguous）、config.py:172-184（NlpConfig）、ledger.py
> （load_corrections/upsert_entry/mark_refined/is_refined）、refine.py
> （PosNerRefiner/apply_fixes/apply_pos_ner_overlay）。

---

# v12（CURRENT）流程

## 圖 1：標注修正閉環（一輪，v12）

```
┌──────────────────────────────────────────────────────────────┐
│              NLP 標注修正閉環（一輪）                           │
└──────────────────────────────────────────────────────────────┘

  [A] prepare-nlp <book> [--confidence X]     HanLP tok/pos/ner（現有 runner 不改）
      │   1. LLM 全書自動修正 POS（kind=pos，tier=config refine_tier）
      │   2. 套用規則：conf ≥ 門檻 → 寫 corrections；< 門檻 → 留 corrections 帶 key
      │   （不 overlay 寫回 sidecar；sidecar 只讀 raw）
      ▼
  nlp/ch{N}.nlp.json (sidecar，V1，只讀 raw)   ◄── corrections.json（SSOT，單檔合一）
      │                                          nlp/corrections.json（POS+NER 帶 kind）
      ▼
  [B] translate <book>                      overlay 即時純函數套用（不落盤）
      │   → translator prompt 加 $nlp_annotations 區塊（直接吃標注，T09 接線）
      ▼
  ZH 譯文 ──► 主上檢視（C3：唯一人工回饋通道）
      │
      ├─ 譯文對 ──► 收斂（停）
      │
      └─ 發現錯（源文標注錯 → 譯錯）
          ▼
  [C] review-nlp <book> [--chapter N] [--sentence S] [--paragraph P]
                        [--confidence X] [--show-low]
      │   1. 範圍內 LLM refine POS+NER（kinds=pos+ner）
      │   2. 套用規則 → corrections revision+1（只寫 corrections，不碰 sidecar/chapters）
      │   3. 印 diff（from→to + confidence + comment + occurrence）
      ▼
  [D] translate <book>                      重譯 → 回主上檢視
      │
      └─► 一輪後無新修正（revision 無變化）→ 收斂（停）
```

## 圖 2：corrections.json 資料契約（SSOT，[定]）

`state/<book>/nlp/corrections.json`（**v12 單檔合一**，POS+NER 靠 `kind` 區分；取代 v9 的 pos.json/ner.json 雙檔）：

```json
{"schema_version": 1, "revision": 7,
 "refined": {"3": {"kinds": ["pos"], "revision": 7, "source_digest": "...", "updated_at": "..."}},
 "entries": [
  {"kind": "pos", "target": "ペニス", "to": "NR", "from": "NN",
   "occurrences": [{"chapter": 3, "text_index": 15, "segment_index": 17, "token": 5}],
   "scope": "global", "confidence": 0.97,
   "comment": "專名（器官），pos 應為 NR",
   "source": "prepare-nlp|review-nlp", "updated_at": "..."},
  {"kind": "ner", "target": "東京大学", "to": "ORGANIZATION", "from": "LOCATION",
   "occurrences": [{"chapter": 3, "text_index": 4, "segment_index": 4, "token": 1}],
   "scope": "local", "confidence": 0.88,
   "comment": "機構名", "source": "review-nlp", "updated_at": "..."}]}
```

| 欄位 | 語意 |
|---|---|
| `kind` | `pos` \| `ner`（**v12 合一關鍵**：POS+NER 同檔，靠 kind 區分）|
| `occurrences` | **chapter/text_index/segment_index/token 四元定位**（雙 key，與 SegmentRef 同構）；**from-match 驗證**（現標注 == from 才套用，防錯位，Oracle #3；**P1-1：pos 與 ner 的 from 皆必填**——NER 只能改既有 span 型別，from:null 由 RefineOutputError 拒絕）|
| `scope` | `global`（全書一致，T06 升 dict_tags 投影）/ `local`（僅列舉 occurrence）|
| `confidence` / `from` / `to` / `comment` / `source` / `updated_at` | provenance（Oracle #1：不寫 sidecar，V1 不遷移）|
| `revision` | 每次寫入 +1；overlay 重跑判斷 + 收斂判斷（一輪無新修正）|
| `refined` | per-chapter refine provenance（kinds/revision/**source_digest**/updated_at），refine 層冪等判斷用——**P1-2：kinds + source_digest 全匹配才視為已 refined**；源文變更（digest 變）或缺 digest 的舊 record → 未 refined → LLM refine 重跑 |

**套用規則**（prepare-nlp 與 review-nlp 共用，全自動 C5）：
- confidence ≥ 門檻（config `confidence_upper` 或 `--confidence` 覆蓋）→ 寫
  corrections（upsert，revision+1；同 target+kind+occurrence 衝突 → 高 confidence 勝，
  低者記 comment）
- confidence < 門檻 → 留 corrections 帶 key，**不套用**（`--show-low` 可掃，C6）
- scope=global 且無歧義 → 全域條目（T06 生成 dict_tags 投影，見
  「T06 dict_tags 投影契約」）；scope=local → 僅列舉 occurrence 套用

### T06 dict_tags 投影契約（主上 2026-08-12 定案：NER 用 BMESO + N-gram key）

> 主上定案（2026-08-12）：「I want NER's dict_tags with BMESO 標注集……
> dict_tags 是 N-gram to target NER，better **2 prefix + target NER** 或
> **target NER + 2 suffix**」。證據：HanLP `Tagger.dict_tags` setter
> （tagger.py:205-225，key 支援 str 或 tuple、value 支援 str 或等長 tuple）、
> `TupleTrieDict.parse_longest`（dictionary.py，trie 連續 n-gram 最長前綴
> 匹配）、demo_ner_dict.py / ner_stl.ipynb cell 9。

- **key**：`tuple[str, ...]`（分詞後 token 序列；trie 匹配要求連續相鄰才命中；
  單 token 亦可為 `str`）。
- **value**：與 key 等長的 tag tuple，每 token 一 tag。**NER 用 BMESO 標注集**
  （Begin/Middle/End/Single/Outside；HanLP 內部稱 IOBES，等價）——單 token
  實體標 `S-{TYPE}`、非實體標 `O`、多 token 實體才用 `B/I/E` 拆分。
- **主上建議 key 形狀（二選一，T06 定案）**：
  - **2 prefix + target**：`{('前詞1', '前詞2', '實體詞'): ('O', 'O', 'S-TYPE')}`
  - **target + 2 suffix**：`{('實體詞', '後詞1', '後詞2'): ('S-TYPE', 'O', 'O')}`
  - 帶前後文是為避免同詞異義（target 單詞在全書其他位置被誤覆寫）。
- **label 來源與 from 的用法**：corrections ner 條目的 `to` 為 msra span
  label（PERSON/LOCATION/ORGANIZATION/...），投影時轉 BMESO `S-{to}`（或
  多 token 時 B/I/E 拆分）。**投影不需要 `from`**——`from`（現標注）的
  from-match 驗證已在 apply_fixes/overlay 完成；dict_tags 是注入建議，HanLP
  只按 n-gram 匹配覆蓋，無 from-match 概念。POS 投影 value 直接用 pos tag
  （無 BMESO；`{('詞1','詞2'): ('tag1','tag2')}`）。
- **來源條目**：scope=global 且 confidence ≥ threshold（與 overlay 同一門檻
  語意）；local 不入投影；同 target 多條保留首見（確定性）。

## 圖 3：prepare-nlp 內部流程（activity，v12）

```
prepare-nlp <book> [--confidence X]
│
├─ 1. 逐章 HanLP tok/pos/ner（現有 runner 邏輯不改，runner.py:141-178）
│     │   → 寫 sidecar（**只讀 raw baseline**，V1，不覆寫）
│
├─ 2. LLM 修正 pass（全書，per chapter batch，kinds=["pos"]）
│     │   輸入 = source text + HanLP pos/ner + tok + tagset 白名單（CTB/npcmj）
│     │   輸出（JSON schema，_ask_json 失敗回退不中斷）：
│     │   {fixes:[{kind,target,from,to,occurrences[],scope,comment,confidence}]}
│
├─ 3. 套用規則（見圖 2）→ 寫 corrections.json（T05 模組 upsert，revision+1）
│     │   （**不 overlay 寫回 sidecar**；overlay 由 translate 消費端即時純函數套用）
│
└─ 4. 冪等（兩層，Oracle review 2026-08-12）：HanLP 層 digest 未變 → 跳過
        重標註；**LLM refine 層以 corrections `refined[chapter]` 判斷——**
        **P1-2：kinds + source_digest 全匹配才視為已 refined**（digest 由
        sidecar 讀取；源文變更 → HanLP 重跑 sidecar → digest 變 → 舊 record
        不匹配 → LLM refine 重跑；缺 digest 的舊 record 亦視為未 refined）。
        既有有效 sidecar 未跑過 refine 仍須完成全書 LLM pass。
```

## 圖 4：review-nlp 內部流程（activity，v12）

```
review-nlp <book> [--chapter N] [--sentence S] [--paragraph P]
                  [--confidence X] [--show-low]
│
├─ 0. --show-low → 掃 corrections.json：列 confidence < 門檻條目（COMMENT 機制，C6）
│      （不寫 sidecar；sidecar 維持 V1 schema 只讀）
│
├─ 1. 範圍解析（可組合，缺省全書）：
│     ├─ --chapter N：單章
│     ├─ --sentence S：單句（segment_ref ch{N}:text{M}:seg{K}，SegmentRef.ref）
│     └─ --paragraph P：章內 text_segments 連續塊（_pack_contiguous L2929）
│
├─ 2. 載入範圍 chapters + sidecar（raw，只讀）→ LLM refine（kinds=["pos","ner"]）
│     └─ --confidence X 覆蓋 config 門檻（主上規格 arg to override）
│
├─ 3. apply_fixes（套用規則見圖 2）→ corrections.json revision+1
│     （**只寫 corrections，不碰 sidecar、不碰 chapters**）
│
└─ 4. 印 diff：from → to + confidence + comment + occurrence
      （無翻譯 gate；不審譯文 C4；無 shadow overlay）
```

## 圖 5：translate 吃標注（定案 B，v12）

```
prepare-nlp / review-nlp → corrections.json（修正 SSOT）
        ▼
translate <book>：orchestrator 翻譯步驟載入 sidecar raw + corrections
        ▼
apply_pos_ner_overlay(sidecar, corrections, threshold=config.nlp.confidence_upper)
        │   ← 消費端即時純函數（v12：不落盤、不寫 sidecar；sidecar 只讀 raw）
        ▼
translator._call_batch(..., nlp_annotations)   ← 新參數
        │   user prompt：$nlp_annotations 區塊
        │     （【專有名詞對照表】後、【前文譯文】前，prompts.py:10 排列）
        │   system：標注是理解輔助；與語境衝突以語境為準，不機械照搬
        ▼
無 sidecar / 標注缺失 → nlp_annotations=None → 原路退化（向後相容，
既有 translator 測試不破；對齊保證等長數組 + 逐段兜底不變）
```

> **> 實作/測試屬 T09（08-12-translator-nlp-consume）**：`apply_pos_ner_overlay`
> 純函數已在 T03 落地（含 threshold kwarg）；orchestrator 接線與 translator
> prompt 區塊由 T09 承擔。

## 圖 6：模組與資料契約（component，v12）

```
cli.py
├─ prepare-nlp ────────► orchestrator（LLM 修正 pass + 套用規則）
│                         ├─ nlp/ledger.py      （corrections 資料層：load/upsert/revision/low-conf/投影）
│                         ├─ nlp/refine.py      （PosNerRefiner + apply_fixes + apply_pos_ner_overlay 純函數）
│                         ├─ nlp/runner.py      （現有，不改；sidecar 唯一寫入者）
│                         └─ pipeline/runstore.py（sidecar 校驗/寫入）
├─ review-nlp ─────────► nlp/refine.py          （範圍 refine + --show-low + diff；只寫 corrections）
└─ translate ──────────► assemble/translator.py （nlp_annotations 參數 + prompt 區塊；T09 接線）

資料契約：
  nlp/corrections.json            ← corrections SSOT（單檔，POS+NER 帶 kind；revision/occurrences/confidence/refined）
  nlp/ch{N}.nlp.json              ← sidecar（V1 raw baseline，只讀；寫入者僅 HanLP runner）
  glossary.db                     ← SSOT（corrections 不觸；只由 extractor/refine/resolve/seed 寫入）
```

## 不變契約（v12）

| 契約 | 驗證 |
|---|---|
| glossary.db 是 SSOT | corrections 不觸 glossary store |
| **corrections.json 是修正 SSOT** | sidecar 是 raw 衍生；overlay 不落盤（消費端即時純函數）|
| **sidecar 只讀** | 寫入者僅 HanLP runner；apply_fixes / overlay / review-nlp 不得寫 |
| translator 對齊保證 | 等長數組 + 逐段兜底不破（translator.py:61-64,107-123）|
| 無 sidecar 退化 | nlp_annotations=None → 既有 translator 測試不破 |
| sidecar V1 schema 不遷移 | confidence/provenance 留 corrections，不寫 sidecar |
| Agent 契約 | _ask_json 失敗回退、stage 自動 |
| 冪等 | HanLP 層：sidecar digest 未變 → 跳過重標註；**LLM refine 層：corrections `refined[chapter]`（kinds + source_digest 全匹配，P1-2）——源文變更 → digest 變 → 重跑；缺 digest 舊 record → 重跑**（ledger.is_refined）；`--force` 強制重跑 refine（P1-3）|
| 字典 key 正規化 | 與 glossary matcher 同（NFKC+casefold）|

## 收斂準則（v12）

- 主上確認譯文正確 → 停；
- 一輪 review-nlp 後無新修正（corrections revision 無變化）→ 停（標注已穩）；
- 同 target+occurrence 連續 2 輪修正建議相同但主上仍不滿意 → 停，主上人工裁定。

---

# 附：已定型 sidecar 契約（r18-resume-nlp，2026-08-11 落地）[定]

`nlp/ch{N}.nlp.json` 結構（寫入方 prepare-nlp / `prepare --nlp` 共用；`nlp-sentence-split` / `nlp-config-params` 在此契約上演進）：

| 欄位 | 值 | 說明 |
|---|---|---|
| `schema_version` | `1`（`NLP_SCHEMA_VERSION`，runstore.py:34） | 輸出契約版本；結構變更時遞增，舊檔視為過期重跑。**v9：維持 V1 不遷移**（confidence/provenance 留 ledger）|
| `source_digest` | source-only SHA-256 | `source_chapter_digest(chapter)`（runstore.py:37-52）：payload 固定 `(chapter.index, text_index, segment.index, segment.source)`，**不含譯文**；源文改邊界/重排即變 |
| `analyzer_id` | 模型註冊名（`HanLPRunner.analyzer_id` = `model_name`） | 分析器身分軸；模型切換後舊標註視為過期。**`model` 欄位已移除**（零讀者，與 analyzer_id 重複） |
| `chapter` / `source_lang` / `segments` / `lexical_evidence` | 既有內容 | 逐段 tok/pos/ner + 章級聚合 |

**讀取校驗（單一 SSOT）**：`RunStore.nlp_chapter_is_valid(ci, *, source_digest=None, analyzer_id, chapter_obj=None)`（runstore.py:304-340）——三項全匹配才有效；任一不符（含舊版無 `schema_version`）視為缺失重跑；`analyzer_id=None`（不支援語言）直接無效。`Orchestrator._load_lexical_evidence` 僅委託此 validator（orchestrator.py:372-390，使用點 :1590/:1658），不內聯任何檢查。

**resume 語意**：`prepare --nlp` 續跑（manifest 存在）時若 `nlp/` 缺檔或章節不完整 → 仍執行 `_run_nlp_annotate`，僅補缺失章節（已存在且校驗通過 skip，冪等）；`prepare` 無 `--nlp` 續跑行為不變。

**v12 補充（2026-08-12，主上定案 A）**：sidecar = **只讀 raw baseline**——
寫入者**僅 HanLP runner**（`prepare --nlp` / `prepare-nlp` 首次落盤的原始
標注）。任何修正路徑（`apply_fixes` / `apply_pos_ner_overlay` / review-nlp）
**不得寫 sidecar**；overlay 是消費端（translate）即時純函數，結果只在記憶體
使用、不落盤。修正 SSOT 是 **corrections.json**（單檔，POS+NER 帶 kind）；
sidecar 與 corrections 的因果：corrections 變 → translate 時 overlay 即時
套用 → translator 吃新標注。baseline 丟失可隨時重跑 HanLP（raw 非資產，
貴的是 LLM（cloud）——主上原話）。

# 附：config `nlp:` 區段契約（nlp-config-params，2026-08-12 落地）[定]

`config.yaml` `nlp:` 區段驅動模型選擇與功能開關（`NlpConfig`，config.py:172-184；無區段 = 現狀 auto 預設）：

| 欄位 | 值 | 語意 |
|---|---|---|
| `token_mtl` | `auto` \| `yes` \| `no` | MTL tok/pos/ner 標註開關；`no` = 不載模型、不產 sidecar、`run_document` 回空統計 |
| `token_eos` | `auto` \| `yes` \| `no` | EOS **選擇/校驗**開關（非句分割執行）；`eos_enabled`/`eos_model_name` 可讀；**實際載入與句界切分僅 T04**（所有權見 T02 prd.md 高熵上下文 §EOS 裁決） |
| `models` | `{zh: ..., ja: ...}` 覆寫 | 語言 → 模型名覆寫；**必須在白名單**（`_KNOWN_MODELS`/`_KNOWN_EOS_MODELS`，runner.py:27-41），未知名拋 `ValueError`（含可用清單），不靜默 fallback |
| `confidence_upper` | 0.9（T03 v12 落地 [定]） | 修正回寫門檻（default）；review-nlp `--confidence` 覆蓋 |
| `refine_tier` | `strong`（T03 v12 落地 [定]） | LLM refine 用 tier |
| `refine_batch_size` | 20（T03 v12 落地 [定]） | per chapter 建議批 |

### 設計意圖（為什麼長這樣，2026-08-12 主上裁決軌跡）

這個區段是「最小可用」的定案產物，**不是**完整的模型管理系統。設計約束來自主上原話
（完整脈絡見 `.trellis/tasks/08-10-T02-nlp-config-params/prd.md` 高熵上下文段）：

1. **「This is hand coded auto translate cli」** —— 這是手寫自動翻譯 CLI，不是企業系統。
   配置層要輕，不為假設中的未來需求設計。
2. **「Use minimal config, fixed policy and config」** —— **固定策略寫死在 code**：
   語言→預設模型表（`runner.py:21-24 _MODELS`）不進 config；config 只做三件事：
   開關（auto/yes/no）+ 選模型變體（可選覆寫）。
3. **「You and oracle are always talking too edge … MAKE A MINIMAL RUNNING SYSTEM FIRST!」**
   —— 砍掉 ModelSpec 註冊表 / 輸出 key 正規化映射等抽象（那正是審查者偏好的 edge case
   考據，被主上否決）。**白名單校驗即足**。
4. **HanLP 任務契約事實（查證官方文件）**：MTL 模型 raw text 一次全出 tok/pos/ner；
   standalone POS 模型吃**已分詞 token 清單**（`pos(['我','的',...])`），不能單獨跑。
   故本區段**只支援 MTL 路線**；standalone tok/pos/ner 選擇（選項 B）明確 out of scope——
   那是 pipeline 組合 + 分層白名單，需另開任務。

### 消費鏈與失效語意（sidecar 校驗鏈，無額外 stale 邏輯）

`HanLPRunner(source_lang, nlp_config)`（runner.py:97）→ `run_document` 逐章落盤 sidecar
（`analyzer_id` = 實際模型名，覆寫時為覆寫值）→ `Orchestrator._load_lexical_evidence` 用
`analyzer_id_for(source_lang, config.nlp)`（orchestrator.py:384）校驗。

- **模型換 → `analyzer_id` 變 → 舊 nlp 檔被 `nlp_chapter_is_valid`（runstore.py:304-340）
  判無效重跑** ——「模型換了會重標註」的正確語意由 T01 sidecar 契約自動提供。
- **`token_mtl: no` → `analyzer_id_for` 回 None → 校驗視為無效 → 不產 sidecar → extractor
  無 tok/pos/ner 可注入，輸出與未開 NLP 完全一致（byte 相同退化，extractor.py:36-37）**。

### 實作注意（trellis-check 抓到的坑，防回歸）

- **覆寫必須同時改載入，不只改 metadata**：`_PIPE_CACHE`/`hanlp.load` 的 key 必須是
  **實際 model_name**（非 source_lang），否則覆寫模型被靜默忽略、仍載語言預設。
- **未知覆寫不得靜默跳過**：orchestrator 捕獲 `ValueError` 後 log 並 **re-raise**，
  否則使用者換錯模型不知道（違反「不靜默」精神）。
- 模型授權：zh/ja MTL 模型為 CC BY-NC-SA 4.0（僅供研究/教學，商用排除）。

---

# Appendix A（DEPRECATED，2026-08-12）：v3 流程圖全文

> **本附錄為 v3 流程圖完整保留（決策軌跡，不刪）**。v3 已作廢（主上第三次
> 方向糾正——「LLM 自動修正標注 + translator 直接吃」取代「人工 review →
> set → freeze → dict 注入」）。**任何未來 AI session 讀到本附錄時必須知道：
> 這是歷史設計，不是現行設計**。現行設計見本文檔 v9 段落。

## v3 圖 1：資料清洗循環總流程（一輪）

```
┌──────────────────────────────────────────────────────────────┐
│                   資料清洗循環（一輪）                          │
└──────────────────────────────────────────────────────────────┘

  [A] prepare-nlp <book>            初始 / 重建標註
      │
      v
  nlp/ch{N}.nlp.json (sidecar)      ← 可丟棄派生
      │
  [B] prepare-nlp-review <book>     LLM 逐章讀 → 候選
      │   ├─ 已 freeze？→ 拒絕（先 unfreeze）
      │   ├─ 候選合併 → source-lexicon.tsv (pending)
      │   └─ 取證 → nlp/review-<ts>/ch{N}.json（可丟棄）
      v
  source-lexicon.tsv (SSOT #1，書根，nlp/ 之外)
      │
  [C] prepare-nlp-set confirm       pending → confirmed
      │   （可反覆 B⇄C）
      v
  confirmed 詞表
      │
  [D] prepare-nlp-set freeze        → source-lexicon.frozen（一輪版本）
      │
      v
  凍結詞表
      │
  [E] prepare-nlp <book>            重建：
      │   1. dict = assets ∪ 凍結 lexicon（唯讀投影）
      │   2. digest 變？→ 清 nlp/ 全量重標註
      │   3. glossary.db 錨點增量同步（只增不刪，見 v3 圖 3b）
      v
  nlp sidecar v2 ＋ glossary.db 錨點
      │
  [F] translate                     現有 extractor 填充 target
      │   （錨點直接填；非錨點衝突機制原樣）
      v
  glossary.db（source→target 完整，SSOT #2）
      │
  [G] prepare-nlp-set unfreeze      → 下一輪
```

## v3 圖 2：prepare-nlp 內部流程（activity）

```
prepare-nlp <book> [--force]
│
├─ 1. 讀輸入
│     ├─ source-lexicon.tsv（confirmed 子集 / frozen 全表）
│     ├─ source-lexicon.frozen（存在？）
│     └─ assets/glossary/{lang}.json（global，glossary-llm-loop 產物）
│
├─ 2. 組裝 dict = global ∪ lexicon（noun/person/honorific/verb/adj 全型別）
│
├─ 3. digest = hash(dict_identity + source_digest)   [設]
│     └─ sidecar 已存在 && digest 相同 && 無 --force → SKIP（冪等）
│
├─ 4. 取 .run.lock（跨進程）
│
├─ 5. 清空 nlp/（僅 sidecar，可丟棄；glossary.db / chapters / manifest 不碰）
│
├─ 6. 逐章：HanLPRunner.run_document(ch, dict)
│     └─ 寫 sidecar（schema_version / source_digest / analyzer_id）[定]
│
├─ 7. glossary 錨點同步（見 v3 圖 3b）
│
└─ 8. 釋放 lock
```

## v3 圖 3a：upsert_term 契約變更後的分支（store.py:380-437）

```
upsert_term(term, chapter):
  BEGIN IMMEDIATE
  existing = get_term(source)
  │
  ├─ existing is None ────────────► INSERT（含空 target 錨點）→ "inserted"
  │
  ├─ existing.target == term.target ► 合併 aliases/補欄位 → "unchanged"
  │
  ├─ existing.target == "" ───────► UPDATE target=新值（填充錨點）→ "filled"   ★契約新增
  │
  └─ else ────────────────────────► 記 term_conflicts + status=conflict → "conflict"
  │                                 （保留既有 target，Oracle P0-2 核心）
  COMMIT
```

## v3 圖 3b：glossary 錨點同步守則（prepare-nlp 第 7 步）

```
for each frozen lexicon 條目（noun / person / honorific）:
  existing = get_term(source)
  │
  ├─ existing is None ─────────────► insert 錨點（target="", type, status=ok）
  │
  ├─ existing.target == "" ────────► merge（重跑同錨點 → unchanged，冪等）
  │
  └─ existing.target != "" ────────► SKIP（既有真實 target 全保留）
  │                                  ★若不 skip：upsert 空 target 會走 conflict 分支，
  │                                   把既有詞打成假衝突——此守則為修正後的關鍵
verb / adj → 不進 glossary.db（僅 dict，無翻譯映射）
```

## v3 圖 4：prepare-nlp-review → lexicon 合併

```
prepare-nlp-review <book> [--chapter N]
│
├─ 0. source-lexicon.frozen 存在？→ 拒絕（先 unfreeze）
│
├─ 1. 讀 chapters/ch{N}.json（source segments）+ nlp/ch{N}.nlp.json
│
├─ 2. LLM（cheap tier）→ {candidates:[{source,type,reason}]}
│     └─ _ask_json parse 失敗 → 回退空清單 + log（Agent 契約，不中斷）
│
├─ 3. 逐候選合併 lexicon（lock + 原子寫）：
│     ├─ 已 confirmed → skip
│     ├─ 已 pending（同 source+type）→ skip（去重）
│     └─ 無 → append pending
│
├─ 4. 取證另存 nlp/review-<ts>/ch{N}.json（reason / 章節 / fingerprint）
│
└─ 5. 完成
```

## v3 圖 5：lexicon 狀態機（兩層）

```
條目層：
  pending ──confirm──► confirmed
     ▲                    │
     │                    ├──remove──►（刪除）
     └──review 合併──      └──編輯──► pending（改類別/內容）

檔案層（source-lexicon.frozen）：
  unfrozen ──freeze──► frozen ──unfreeze──► unfrozen（下一輪）
  frozen 時：review 合併拒絕；prepare-nlp 用全表；set confirm 拒絕
```

## v3 圖 6：模組與資料契約（component）

```
cli.py
├─ prepare-nlp ────────► orchestrator.prepare_nlp_rebuild()
│                         ├─ nlp/lexicon.py      （TSV 讀寫 / frozen / digest）
│                         ├─ nlp/runner.py       （+dictionary 參數、_PIPE_CACHE key 含 dict 身份）
│                         ├─ glossary/store.py   （upsert_term "filled" 規則）
│                         └─ pipeline/runstore.py（sidecar 寫入）
├─ prepare-nlp-review ──► nlp/review_nlp.py      （LLM 候選 → 合併 lexicon）
├─ prepare-nlp-set ─────► nlp/lexicon.py         （list/confirm/freeze/unfreeze）
└─ (既有) translate ────► glossary/extractor.py  （填充 target）

資料契約：
  source-lexicon.tsv / .frozen   ← SSOT #1（書根，nlp/ 之外，任何命令不得刪）
  nlp/ch{N}.nlp.json             ← sidecar（可丟棄；契約見「附：已定型 sidecar 契約」[定]）
  nlp/review-<ts>/ch{N}.json     ← 取證（可丟棄）
  glossary.db                    ← SSOT #2（只增不刪；錨點 + extractor/refine/seed）
  assets/glossary/{lang}.json    ← global（glossary-llm-loop 專屬寫入）
```

## v3 已知殘餘風險（對抗性自查，保留）

1. **錨點同步假衝突**（已修）：v3 圖 3b 的 SKIP 守則
2. **digest 語意** [設]：dict 身份納入 digest 屬 `prepare-nlp` 命令設計（v3 概念；
   v9 由 ledger revision 承擔 dict 變更偵測）
3. **未 freeze 時的 prepare-nlp**：用 confirmed 子集重建（v3 概念，v9 作廢）
4. **review 並發**：多章並行寫需 lock + 原子寫（v9：ledger 寫入沿用）
5. **LLM 品質**：候選只污染 pending，不污染 SSOT/DB（v3 概念；v9 由 confidence
   門檻 + --show-low 承接精神）
