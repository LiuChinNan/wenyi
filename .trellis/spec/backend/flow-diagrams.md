# prepare-nlp 命令家族 — 流程圖與狀態機（backend spec）

> 供深入檢視設計。所有圖為 ASCII 流程圖/狀態機。證據錨點：store.py:380-437（upsert_term）、extractor.py:300-313、orchestrator.py:608-641（_run_nlp_annotate；續跑分支 :540-546；_resume_nlp_annotate :643-661；_load_lexical_evidence :372-390）、runstore.py:150-191。
>
> **契約狀態標記**：`[定]` = 已定型契約（r18-resume-nlp 落地）；`[設]` = 設計中（未來命令，owner 見 design.md）。

## 圖 1：資料清洗循環總流程（一輪）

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
  [E] prepare-nlp <book>            重建（見圖 2）：
      │   1. dict = assets ∪ 凍結 lexicon（唯讀投影）
      │   2. digest 變？→ 清 nlp/ 全量重標註
      │   3. glossary.db 錨點增量同步（只增不刪，見圖 3b）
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

## 圖 2：prepare-nlp 內部流程（activity）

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
│        （dict_identity 屬 prepare-nlp 命令設計；`prepare --nlp` 現況
│         僅用 source_digest 判冪等，見「附：已定型 sidecar 契約」）
│
├─ 4. 取 .run.lock（跨進程）
│
├─ 5. 清空 nlp/（僅 sidecar，可丟棄；glossary.db / chapters / manifest 不碰）
│
├─ 6. 逐章：HanLPRunner.run_document(ch, dict)
│     └─ 寫 sidecar（schema_version / source_digest / analyzer_id）[定]
│        欄位與校驗語意見「附：已定型 sidecar 契約」；寫入方必須遵此
│
├─ 7. glossary 錨點同步（見圖 3b）
│
└─ 8. 釋放 lock
```

## 附：已定型 sidecar 契約（r18-resume-nlp，2026-08-11 落地）[定]

`nlp/ch{N}.nlp.json` 結構（寫入方 prepare-nlp / `prepare --nlp` 共用；`nlp-sentence-split` / `nlp-config-params` 在此契約上演進）：

| 欄位 | 值 | 說明 |
|---|---|---|
| `schema_version` | `1`（`NLP_SCHEMA_VERSION`，runstore.py:34） | 輸出契約版本；結構變更時遞增，舊檔視為過期重跑 |
| `source_digest` | source-only SHA-256 | `source_chapter_digest(chapter)`（runstore.py:37-52）：payload 固定 `(chapter.index, text_index, segment.index, segment.source)`，**不含譯文**；源文改邊界/重排即變 |
| `analyzer_id` | 模型註冊名（`HanLPRunner.analyzer_id` = `model_name`） | 分析器身分軸；模型切換後舊標註視為過期。**`model` 欄位已移除**（零讀者，與 analyzer_id 重複） |
| `chapter` / `source_lang` / `segments` / `lexical_evidence` | 既有內容 | 逐段 tok/pos/ner + 章級聚合 |

**讀取校驗（單一 SSOT）**：`RunStore.nlp_chapter_is_valid(ci, *, source_digest=None, analyzer_id, chapter_obj=None)`（runstore.py:304-340）——三項全匹配才有效；任一不符（含舊版無 `schema_version`）視為缺失重跑；`analyzer_id=None`（不支援語言）直接無效。`Orchestrator._load_lexical_evidence` 僅委託此 validator（orchestrator.py:372-390，使用點 :1590/:1658），不內聯任何檢查。

**resume 語意**：`prepare --nlp` 續跑（manifest 存在）時若 `nlp/` 缺檔或章節不完整 → 仍執行 `_run_nlp_annotate`，僅補缺失章節（已存在且校驗通過 skip，冪等）；`prepare` 無 `--nlp` 續跑行為不變。

## 附：config `nlp:` 區段契約（nlp-config-params，2026-08-12 落地）[定]

`config.yaml` `nlp:` 區段驅動模型選擇與功能開關（`NlpConfig`，config.py:172-184；無區段 = 現狀 auto 預設）：

| 欄位 | 值 | 語意 |
|---|---|---|
| `token_mtl` | `auto` \| `yes` \| `no` | MTL tok/pos/ner 標註開關；`no` = 不載模型、不產 sidecar、`run_document` 回空統計 |
| `token_eos` | `auto` \| `yes` \| `no` | EOS **選擇/校驗**開關（非句分割執行）；`eos_enabled`/`eos_model_name` 可讀；**實際載入與句界切分僅 T04**（所有權見 T02 prd.md 高熵上下文 §EOS 裁決） |
| `models` | `{zh: ..., ja: ...}` 覆寫 | 語言 → 模型名覆寫；**必須在白名單**（`_KNOWN_MODELS`/`_KNOWN_EOS_MODELS`，runner.py:27-41），未知名拋 `ValueError`（含可用清單），不靜默 fallback |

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

## 圖 3a：upsert_term 契約變更後的分支（store.py:380-437）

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

## 圖 3b：glossary 錨點同步守則（prepare-nlp 第 7 步）★含修正後關鍵守則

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

## 圖 4：prepare-nlp-review → lexicon 合併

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

## 圖 5：lexicon 狀態機（兩層）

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

## 圖 6：模組與資料契約（component）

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

## 已知殘餘風險（對抗性自查）

1. **錨點同步假衝突**（已修）：圖 3b 的 SKIP 守則——若無，既有 target 詞會被空 target upsert 打成 conflict
2. **digest 語意** [設]：未來 `prepare-nlp` 重建須含 dict 身份（assets + lexicon），否則換 dict 不觸發重建；現行 `prepare --nlp` 僅 source-only digest（已定型，見附錄）——dict 身份納入 digest 屬 `prepare-nlp` 命令設計，不得在 `prepare --nlp` 靜默加料
3. **未 freeze 時的 prepare-nlp**：用 confirmed 子集重建（freeze 只是 review 合併閘門，非重建必要條件）——語意要在 CLI 文案明定
4. **review 並發**：多章並行寫 lexicon 需 lock + 原子寫（圖 4 第 3 步）
5. **LLM 品質**：候選只污染 pending，不污染 SSOT/DB——殘餘風險受控