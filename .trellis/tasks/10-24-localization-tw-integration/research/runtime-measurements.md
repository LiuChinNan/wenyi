# 既有 runtime 量測（2026-10-24，全部離線實測）

> 狀態：planning research。本檔存可重現指令與原始輸出；v4 設計引用本檔數字。

## 1. 真實請求形狀（Translator → Agent._ask_json → LLMClient.complete → fake provider）

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python - <<'PY'
# Capture(LLMClient)._complete 記錄 messages；Translator.__init__(client, Config(source_lang='ja', target_lang='zh_TW'))
# translate_batch(['窓の外では雨が降っている。'])
# bundle=strategy：全部 9 份（SKILL 去 frontmatter + 每檔前加【參考文件：…】殼行）；est=ceil(chars/1.4)（llm/budget.py:29,46）
PY
```

| 量 | 值 |
|---|---:|
| render-only system（translator_system, ja→zh_TW） | 4,589 chars |
| **最終請求 system**（ translator.py:114-117 追加 NLP/INLINE/PRAGMATICS） | **5,429 chars** |
| user（中性單句） | 227 chars |
| `estimate_messages_tokens`（全 messages） | **4,041 est tokens** |
| 構造注入 all-9（僅前綴） | system 104,982 chars → **75,150 est** |
| 構造注入 v3 七檔 | system 69,334 chars → 49,687 est |

`base.complete()` 受 ledger clamp（llm/base.py:175-179）：

| ledger | all-9 注入 | v3 七檔 | 現行 |
|---|---|---|---|
| 32,768 | rejected（“请求总帐不足”，0 provider calls） | rejected | accepted（output 28,727） |
| 65,536 | rejected | accepted（output 15,849） | accepted |
| 131,072 | accepted（output 55,922） | accepted | accepted |

`_split_title_batch` 單條仍超即 ValueError（budget.py:80-85）：構造 payload 在 `input_budget_for(65536,4096)=61440` 下炸（est 75,150 > 61,440）。

**實際 config：`config.yaml llm.max_tokens=100,000`**（先前「預設 None、今天不炸」說法來自 config.py 預設值，不是實際設定）。100k − 75,150 = 24,850 輸出餘裕；克制但批次 user 一大仍會縮到 <CLAMP_FLOOR=4096 → fail-loud。

## 2. 各 stage rendered system 體積（ja→zh_TW，render 預設值）

```
translator_system 4589 · title_translator_system 2323 · polisher_system 4021
polisher_expand 4242 · polisher_drill 3991 · reviewer 4074 · review_agent 5203
review_arbiter 3381 · review_fixer 2893 · glossary_extractor 7334
glossary_refine 4688 · glossary_merge 1534 · canonicalize 707
vote_merge_term 4396 · vote_merge_term_batch 4407
```

## 3. per-stage 注入矩陣（**歷史 100k 單請求假設；已被 §7 的 50k 取代**，est=ceil(chars/1.4)）

| Stage | 注入 | 注入 char/est | 最大 system 總 est | ledger100k 輸出餘裕 |
|---|---|---:|---:|---:|
| translate | 殼+vocabulary+zh_TW+japanese+challenges | 61,987 / 44,277 | 47,555 | 52,445 |
| title | 殼+vocabulary+zh_TW | 25,797 / 18,427 | 20,086 | 79,914 |
| polish×3 | 同 title | 18,427 | 21,457 | 78,543 |
| review×4 | 殼+vocabulary+challenges | 30,519 / 21,800 | 24,710 | 75,290 |
| glossary 族×6 | 殼+vocabulary+terminology-workflow | 18,154 / 12,968 | 18,206 | 81,794 |

## 4. 文件清點（vendor HEAD 95a0c507，工作樹 clean）

all-9 = 99,394 chars / 118,983 bytes / 3,117 行；v3 glob（SKILL+6 references）63,809 chars，漏 `translation-challenges.md`（20,680）與 `tools-resources.md`（14,905）。

## 5. 測試路徑事實

- `pytest trans_novel/` → exit 5，0 collected；`trans_novel/tests/` 不存在 → exit 4。
- 實根：`tests/`（pyproject.toml:57）。`tests/` 已有 `test_llm_budget.py`、`test_title_batch_budget.py`、`test_config.py`。

## 6. 離線指令留存

```bash
python3 pytest trans_novel/ --collect-only -q -p no:cacheprovider   # exit 5 no tests collected
ls trans_novel/tests/                                               # 不存在
grep max_tokens config.yaml                                         # 100000（單請求 ledger；非總帳）
```

## 7. 100k/請求更正（2026-10-24 主上裁示；§7 舊 50k 版作廢）

前提更正：`llm.max_tokens: 100000` 是**每個請求**的 input+output 總帳；兩個併發請求各 100,000（合計 200,000）。`llm.max_tokens` 在 code 是單請求 ledger（`llm/budget.py:3-12`），程式不會依併發數自動除二；同檔註解「本地 vLLM 單進程可達 200k，兩併發進程各分 100k」與此一致。**先前把 100k 當總帳除成 50k 的解讀作廢。**

`input_budget_for(100_000, 4_096) = 95_904`（僅為 split 基準；`clamp_output_tokens` 仍會在請求時檢查 `ledger − est_input ≥ 4096`）。

| 配置 | system est | 對 95,904 輸入預算 | 對 100k 的輸出餘裕（未含 user） |
|---|---:|---:|---:|
| 現行 translator（無注入） | 4,041 | 可 | 95,959 |
| all-9 注入 | 75,150 | 可（但僅餘 20,754） | 24,850 |
| v3 七檔注入 | 49,687 | 可 | 50,313 |
| **現行預設 translate（guide+rows）** | **2,788** | **可** | **97,212** |
| opt-in translate（skill+vocab+zh_TW；zh 來源） | 20,985 | 可 | 79,015 |
| **現行 review（不注入 vendor/rows）** | **1,371** | **可** | **~98,629** |
| title 三檔 | 20,086 | 可 | 79,914 |
| polish 三檔 | 21,299 | 可 | 78,701 |
| glossary 族 | 18,206 | 可 | 81,794 |

**2026-10-25 更正**：`translation_challenges`／`tools_resources` 改 reference-only；
review 不再注入 vendor 文件。上表舊的「translate 完整組」「review 四檔」僅保留
歷史對照，不是現行預設。實際請求量測見 §8。

結論：100k/請求下全量注入**技術上可塞**（all-9 仍留 24,850 輸出），但 translate 的實際 user（glossary＋正文，常數千至數萬 chars）會吃掉餘裕；177B（Strata）雖有 262K 原生 context，實際 n_ctx=100k／兩併發，長參考仍會壓縮輸出與注意力。小 guide（約 500-800 中文字，est 約 357-571）是主要控制槓桿；vendor 全文只作 per-stage 參考，不作 guide。

以上 est 皆 `ceil(chars/1.4)` 保守上界，不是 tokenizer 實測；100k 是否為模型真實 `max_model_len` 仍需 vLLM `/v1/models` 探針。兩個併發請求不共享 ledger。

## 8. Stage 3 注入後真實請求探針（zh→zh_TW，20 段）

```text
config: regional.enabled=true, vendor_path=vendor, db_path=temp regional.db
source=zh, target=zh_TW, llm.max_tokens=100000
client: Capture(LLMClient), 記錄 messages 後回 20 個譯文
```

輸出：

```json
{"calls":1,"segments":20,"system_chars":3359,"user_chars":543,"est_input_tokens":2788,"output_margin_at_100k":97212,"accepted_by_clamp":true,"has_shell":false,"has_rows":true,"stage":"Translator"}
```

判讀：

- 預設 `stage_files={}`：zh 來源 translate 只載本地 guide＋命中 rows；不載
  `skill`／`vocabulary`／`chinese_traditional`／`japanese`／`english`／
  `challenges`／`tools`。
- 20 段短句 user 只有 543 chars；實際長批次 user 會增加，但仍有 97,212 est 餘裕。
- `has_shell=false` / `has_rows=true`：預設不注入 vendor block，只 append rows。
- **Reviewer 實測**：`reviewer_system` 1,919 chars（zh 來源、無 honorific policy），
  不再有 49,088 chars 的 vendor 垃圾；review 的 `stage_files={}`、無 rows。
- opt-in translate 文件（skill/vocab/chinese）時另測 system 29,378 chars、
  est 21,373、餘裕 78,627；那是可選實驗，不是預設。

## 9. 真實 log 事故與修正（2026-10-25）

實際 `state/那些年_属于我的校园女神_改写/llm_request_logs.jsonl`：

- `Reviewer` request：system **49,088 chars**，refs = `skill`、`vocabulary`、
  `translation_challenges`、`tools_resources`；user 17,185／20,296 chars。
- 沒有 `english.md`／`japanese.md`，但上述文件本身混入 en/ja/zh 示例與資源；
  system 的 vendor `vocabulary` 表又與 user 的專案 glossary 形成兩份術語表。
- 根因：`DEFAULT_STAGE_FILES["review"]` 把整個 review 參考庫注入，且 `ALL`
  再把 `skill` 套到所有 stage；stage 粒度不是 agent 任務粒度。
- 修正：`review: ()`；`translation_challenges`／`tools_resources` reference-only；
  `ALL` 移除；`HONORIFIC_PROSODY_POLICY` 改為只在 `src=ja` 注入。
- 修正後 probe：`reviewer_system` 1,919 chars、無 rows；預設 translate system
  3,359 chars、est 2,788、餘裕 97,212；opt-in vendor 文件時 29,378 chars。

## 10. 新書全量 log 驗證（2026-10-25，ja→zh_TW）

書：`state/全裸が合法のセックス大国に来たのに_日本人のオタ入ってるむちむち眼鏡の女の子とだけセックスしまくる話/llm_request_logs.jsonl`

抽樣時 log 仍在增長；Oracle 讀到 898 行／449 requests，parent 稍後讀到 906 行／453
requests。兩者不矛盾，是 append-only log。

- 全量 marker：`【台灣用語規範包`=0、`【參考文件：`=0、`【區域用語參考`=0。
- Translator：116 requests；system 固定 **5,797 chars**。
- Translator system 同時含 `【目標語契約】`、`若流程經過中文中介`、日文敬稱政策；
  與 current code 重建 byte-equal（Oracle 以 log:415 驗證）。
- 本 log 只走 ja 來源；zh/en guide 未被呼叫。Reviewer/polish/title 未呼叫。
- max user request：`Analyzer` log:331，user 128,544 chars，system 5,194，
  max_tokens 4,472；屬既有 analyzer 預算風險，不是 regional 注入。
- regional DB rows 命中 0；不代表 DB 空，只代表本批文本沒有對照命中。

結論：**prompt 到達已證實，品質效果未證實**；不得把「有注入」報成「有改善」。
