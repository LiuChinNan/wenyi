# Design — R-18 語域守恆：`prepare --nlp` + extractor 注入 + glossary refine

## Why

glossary 目前是「譯文衍生」的——extractor 只看譯者實際寫了什麼，軟化詞（肉棒→勃挺）被當成真譯法快照凍結。本設計讓 glossary 變成「源文錨定」：`prepare --nlp` 在翻譯前用 HanLP 本地標註源文（tok+pos+ner），extractor 因此能看到源文名詞/實體，不受譯文軟化影響。

## What（三個可獨立驗證的交付）

1. **`prepare --nlp`**：HanLP 依 source_lang 切換模型，逐章解析源文，輸出 `state/{title}/nlp/ch{N}.nlp.json`
2. **extractor 注入**：`GLOSSARY_EXTRACTOR_USER` 附加 `$nlp_annotations` 段（章級聚合清單），提取器看到源文名詞/實體
3. **`glossary refine`**：既有 LLM client 深度研究指定 term，回寫 glossary.db

## Not Doing

- ❌ `--nlp` 不直接寫 glossary.db（Q2=A：target 仍由譯文決定，不動 extractor 快照語義）
- ❌ 不接 web search API（D5=A：LLM 深度研究，零新依賴）
- ❌ 不改 extractor 快照行為、不遷移既有 state、不訓練模型
- ❌ 不用 XLMR 多語模型（D2b=B：雙語各一）

## 決策記錄

| # | 決策 | 證據 |
|---|---|---|
| D1 | `prepare --nlp` 開關（非獨立命令） | prd D1 |
| D2b | zh=CLOSE_ELECTRA_SMALL(114MB) / ja=NPCMJ_BERT_BASE(398MB)，依 source_lang 切換 | spike 實測，prd D2b |
| D4 | R-18 核心=seed+regex（模型無關）；POS 只輔助過濾 | prd D4 |
| D5 | glossary refine 用既有 LLM client（零新依賴） | prd D5 |
| D6 | **NLP 注入既有 glossary prompt（主上 2026-08-10 定案）**：原文 + TOK/NER/POS 標注當作**輸入證據**，餵給既有 `GLOSSARY_EXTRACTOR` prompt——不是新 pipeline/候選隊列/新 stage。目的：(a) 提高既有 glossary prompt 品質（source 詞彙抓得更準），(b) review 對照標注過的 source 有真相可依。NLP 標注 = LLM 的證據輸入；glossary SSOT 照舊；不動 extractor 輸出路徑，只增強輸入 | 主上指示 + oracle 二輪 |
| D7 | 授權：HanLP code Apache-2.0（商用 OK）；**zh/ja 模型 CC BY-NC-SA 4.0（僅供研究/教學）** → 商用排除 HanLP 模型；jieba MIT 無風險 | prd D3，oracle 成本核實 |

## 資料流

```
prepare --nlp
  └→ HanLPRunner.run(doc)          # 新模組 trans_novel/nlp/runner.py
       ├→ 依 doc.source_lang 選模型（zh/ja，其他語言→警告+跳過）
       ├→ 逐章逐段 parse → normalize {tok, pos, ner}
       └→ store.save_nlp_chapter(ci, ...) → nlp/ch{N}.nlp.json

translate 期間（既有流程不變）
  └→ _extract_batch_glossary(...)
       ├→ extract_and_store(..., nlp_annotations=章級聚合清單)   # 新增參數
       │    └→ extract() render GLOSSARY_EXTRACTOR_USER + $nlp_annotations
       └→ upsert_term 照舊（target 由譯文決定）

glossary refine --source <term> [--input <book>] [--target <t>] [--yes]
  └→ 讀 glossary.db → 組 GLOSSARY_REFINE prompt（新模板）
  └→ LLM 深度研究（source 語義→候選譯法→note/aliases 建議）
  └→ 顯示建議 → 確認（或 --yes）→ upsert_term 回寫
```

## 契約

### 1. HanLPRunner（新：`trans_novel/nlp/runner.py`）

```python
class HanLPRunner:
    def __init__(self, source_lang: str): ...
    # 模型註冊表（lazy load，進程內單例）
    #   zh: CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_SMALL_ZH
    #   ja: NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA
    #   other: raise UnsupportedLanguageError（prepare 捕獲→警告+跳過）

    def parse_segment(self, source: str) -> dict:
        # 回傳 normalize 後 {tok: [...], pos: [...], ner: [...]}
        # zh: tok/fine, pos/ctb, ner/msra（取 ontonotes 也行，見下）
        # ja: tok/fine, pos/npcmj, ner
        # 空段回傳 {"tok": [], "pos": [], "ner": []}

    def aggregate_chapter(self, segments: list[dict]) -> dict:
        # 章級聚合：高頻名詞（top N by POS）+ NER 實體（去重計數）
        # 結構見下方「nlp JSON 格式」
```

- **依賴**：hanlp（base，非 full/tf）+ torch。**transformers 需 pin `<4.55`** — **DEPRECATED: superseded by tested `<5` constraint**（5.x 移除 `encode_plus`，spike 實測 AttributeError；4.54.1 正常；後續驗證 `<5` 可行）。
- **載入策略**：runner 進程內單例，`prepare --nlp` 一次 load 一個模型；每段解析 0.0–0.1s。
- **輸出欄位命名**：統一 `{tok, pos, ner}`；pos/ner 標籤集依語言不同（zh=CTB9/MSRA，ja=NPCMJ/UD），下游只依賴「名詞類標籤」與「NER 實體存在與否」，不硬編碼標籤名。

### 2. nlp JSON 格式（`state/{title}/nlp/ch{N}.nlp.json`）

```json
{
  "chapter": 0,
  "source_lang": "ja",
  "model": "NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA",
  "segments": [
    {"index": 0, "tok": ["..."], "pos": ["..."], "ner": [["ＯＬ","PERSON",21,22]]}
  ],
  "lexical_evidence": {
    "nouns": [{"surface": "クリトリス", "occurrence_count": 3}, ...],
    "entities": [{"surface": "ＯＬ", "label": "PERSON", "occurrence_count": 5}, ...]
  }
}

- `segments` 保留原始標註（供 review/未來複用）；`lexical_evidence` 是 prompt 注入用的聚合清單（原 JSON key 為 `aggregate`，fix-4 重命名為 `lexical_evidence`；`aggregate_chapter` 方法名不變）。
- 寫入用 `RunStore.save_nlp_chapter`（新方法，原子寫，模式照 `save_chapter`）。

### 3. RunStore 擴充（`trans_novel/pipeline/runstore.py`）

```python
@property
def nlp_dir(self) -> str:
    return os.path.join(self.run_dir, "nlp")

def nlp_path(self, ci: int) -> str:
    return os.path.join(self.nlp_dir, f"ch{ci}.nlp.json")

def save_nlp_chapter(self, ci: int, data: dict) -> None: ...  # 原子寫
def load_nlp_chapter(self, ci: int) -> dict | None: ...        # 缺檔回 None
```

### 4. prepare 命令擴充（`trans_novel/cli.py` + `orchestrator.py`）

- CLI：`prepare` 加 `--nlp` flag（`cli.py:558-566`），傳給 `_prepare_impl` → `orch.prepare(input, nlp=True)`
- Orchestrator：`prepare()` 加 `nlp: bool = False` 參數；`_prepare_locked` 完成初始化後，若 `nlp` 且 runner 支援該語言 → 逐章 parse + save；不支援語言 → 警告 + 跳過（不失敗）
- **續跑相容**：`store.exists()` 續跑路徑不重跑 NLP（manifest 是完成標誌）；nlp 檔案缺失時 translate 階段 extractor 自動退化（`load_nlp_chapter` 回 None → 不注入）

### 5. extractor 注入（`trans_novel/glossary/extractor.py` + `agents/prompts.py`）

- `GlossaryExtractor.extract()` 加 `nlp_annotations: str | None = None` 參數；非 None 時 render user prompt 附加 `nlp_annotations=`（新模板變數）
- `extract_and_store()` 加 `nlp_annotations` 穿透參數
- 呼叫點 `_extract_batch_glossary`（orchestrator.py:1531）：依 `chapter` 讀 `store.load_nlp_chapter(chapter)`，取 `lexical_evidence` 序列化成注入文字；缺檔回 None
- **入庫收斂（fix-4）**：extractor/refiner/manual 三條 writer 路徑都改呼叫 `GlossaryStore.validate_term_claim(writer=..., ...)`（store.py:321 新增），再由它委派 `validate_term_input` 作 final gate。設計詳見 spec `glossary-guidelines.md` §1.8（Evidence-Bound Lexical Claim 框架：NLP 標註是 source lexical-evidence 投影，不是 glossary 候選）。
- `GLOSSARY_EXTRACTOR_USER` 模板新增段：

```
【源文 NLP 標註（tok+pos+ner 聚合，供參考：源文名詞與實體）】
$nlp_annotations
```

- **退化保證**：`$nlp_annotations` 為空/None 時輸出與現況完全一致（不重寫 prompt 其他部分）

### 6. glossary refine（`trans_novel/cli.py` + `agents/prompts.py` + 新 `glossary/refiner.py`）

- CLI 子命令（`glossary_app`，cli.py:707-784 附近）：
  - `glossary refine --source <term> [--input <book>] [--target <t>] [--yes]`
  - `--input` 定位 state 目錄（`_runstore_for` 模式）；缺省用 cwd 書
  - 無 `--source` → 列出 open conflicts 供挑選
- 新 prompt `GLOSSARY_REFINE_SYSTEM/USER`（prompts.py）：要求 LLM 對 term 做深度研究（語義→候選譯法→note/aliases/rationale），輸出 JSON
- 新 `glossary/refiner.py`：`Refiner(client, config)` 組 prompt → `_ask_json` → 顯示建議 → 確認（`--yes` 跳過）→ `GlossaryStore.upsert_term` 回寫（沿用 conflict 機制）
- **回寫語義**：與 resolver 一致——若 target 與現有不同 → 走 `upsert_term` 的 conflict 分支；使用者想強制覆寫 → 提示用既有 `glossary resolve`

## 相容性 / 回滾

- `--nlp` 是 opt-in flag：不傳 = 現況零變化
- nlp 檔案缺失 = extractor 零注入 = 現況
- transformers pin 是環境變更（base env 已降到 4.54.1），repo 無 transformers 依賴（pyproject grep 0 match），不影響既有功能
- 新檔案全部新增；既有檔案僅加參數（預設 None/False）與模板段（空值退化）

## 驗收（對應 prd Acceptance）

| 驗收 | 驗證 |
|---|---|
| `prepare --nlp` 產 nlp/ch{N}.nlp.json | 跑那些年 ch2 → 檔案存在、`lexical_evidence.nouns` 含 肉棒/乳峰/龜頭 |
| extractor 注入生效 | 跑 translate ch2 某批 → events.jsonl 顯示 glossary 抽取含源文名詞 |
| ja 側 | 跑全裸書 ch2 --nlp → nlp JSON 含 クリトリス/チ×ポ（POS N/NPR） |
| refine 回寫 | `glossary refine --source クリトリス --input <全裸書>` → upsert 成功、conflict 機制正常 |
| 退化 | 無 nlp 檔案時 translate 行為與改前一致（不注入） |