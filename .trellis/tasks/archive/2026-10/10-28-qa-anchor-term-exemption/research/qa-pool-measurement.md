# Gate 0 量測：QA 一致性掃描的術語池成本與既有 issues 分類

- **任務**：`.trellis/tasks/10-28-qa-anchor-term-exemption`（PRD D1）
- **日期**：2026-10-28
- **性質**：唯讀量測，零 LLM 呼叫，零 `state/` 寫入（收尾 `git status --porcelain -- state trans_novel tests` 為空）
- **腳本**：`research/measure_pool.py`（可重跑；原始輸出 `research/qa-pool-measurement.raw.json`）

---

## 0. 樣本去重與對位（先講清楚算了什麼）

`state/` 下共 **4 個** `qa/qa-*/result.json`，但只有 **2 個 distinct `qa_id`**，且**全部來自同一本書**
（`全裸が合法のセックス大国に来たのに…`）。四份檔案的 md5：

| result.json 路徑 | qa_id | md5 |
|---|---|---|
| `…話.bak_apply_1026_0028/qa/qa-20261025-210956-344718/` | qa-20261025-210956-344718 | `7e3f2d1a…` |
| `…話.bak_apply_1028/qa/qa-20261025-210956-344718/` | qa-20261025-210956-344718 | `7e3f2d1a…` |
| `…話/qa/qa-20261025-210956-344718/` | qa-20261025-210956-344718 | `7e3f2d1a…` |
| `…話/qa/qa-20261028-062905-095998/` | qa-20261028-062905-095998 | `77b6a415…` |

三份 `qa-20261025-…` 是**位元組完全相同**的副本。去重後只算 2 次。

**保留哪一份**：以「該 run 目錄的章節快照能否重算出 result.json 裡存的 `chapter_digests`」為準
（`RunStore(create=False)` + `ConsistencyChecker.chapter_qa_digests`）。結果：

| qa_id | 重算 digests 相符的 run 目錄 | 本報告採用 |
|---|---|---|
| `qa-20261025-210956-344718` | **僅** `…話.bak_apply_1026_0028` | 該目錄 |
| `qa-20261028-062905-095998` | **僅** `…話`（現行目錄） | 該目錄 |

> 注意：現行目錄與 `.bak_apply_1028` 裡那份 `qa-20261025-…/result.json` 雖然檔案相同，但其
> `chapter_digests` 已**對不上**該目錄現在的 chapters（1025 之後章節被重譯）。因此量測一律以
> 「digests 相符的章節快照 + 同目錄 `glossary.db`」為準，避免拿新章節配舊 qa 結果。

**語言對位**：`system_digest` 只有用 `src=ja, tgt=zh_TW`（repo 根 `config.yaml:3` `target: zh_TW`）
重算才會等於存檔值 `0505bc38…`；用 `tgt=zh` 不會。兩份 qa 記錄的 `system_digest` 皆為
`0505bc38d6974b9350dcb9ee967937327969f029b05699a37d55342cf6c362ad`，與現行程式重算值**一致**。

**路徑判定**：兩份記錄的 `ledger` 皆為 `100000`（＝`config.yaml:28` 的 `llm.max_tokens`）→
實際走的是 **`check()` 的分塊路徑**（`consistency.py:151-203`），**不是** legacy `_check_single`。

---

## 1. 池大小（`all_terms()` vs `terms_active()`）

兩次 qa 使用同一本書、`glossary.db` 內容等價（三份 db 的 md5 不同但池統計一致：399/80/319）。

| 池 | 總數 | rigid | anchor | rigid % | anchor % |
|---|---|---|---|---|---|
| `all_terms()`（`check()` 分塊路徑用的池） | **399** | **80** | **319** | **20.1%** | **79.9%** |
| `terms_active()`（legacy `_check_single` 用的池） | **399** | **80** | **319** | 20.1% | 79.9% |

`terms_active` 與 `all_terms` 在此書完全相同（無 `status='retired'` 條目）。

`all_terms` type 分佈（399 條）：

| type | 條數 | binding |
|---|---|---|
| TERM | 189 | anchor |
| IDIOM | 31 | anchor |
| PERSON | 29 | rigid |
| ACTION | 24 | anchor |
| FOREIGN_LANG | 23 | anchor |
| BODY_PART | 23 | anchor |
| WORK_OF_ART | 17 | rigid |
| CONCEPT | 14 | anchor |
| SETTING | 10 | rigid |
| STATE | 10 | anchor |
| GPE | 7 | rigid |
| FAC | 6 | rigid |
| LOC | 5 | rigid |
| ORG | 4 | rigid |
| PRODUCT | 3 | anchor |
| ITEM / LANGUAGE / LOCATION / NORP | 各 1 | 1 anchor / 3 rigid |

`rigid` 80 條 = PERSON 29 + WORK_OF_ART 17 + SETTING 10 + GPE 7 + FAC 6 + LOC 5 + ORG 4 + LOCATION 1 + NORP 1。

---

## 2. 實際注入池（照 `check()` 路徑重算）

`_chapter_digest_blocks(store)` → 39 章 → `_split_chunks` 在 `budget_tokens = 100000 − 4096 = 95904`
下 **只切出 1 個 chunk**（39 章全在一塊）。逐 chunk 以 `GlossaryStore.terms_in(all_terms, chunk_text)`
求子集，整池聯集如下：

| qa_id | 章塊 | chunk 數 | **注入池總數** | rigid | anchor | rigid % | anchor % |
|---|---|---|---|---|---|---|---|
| `qa-20261025-210956-344718` | 39 | 1 | **5** | 4 | **1** | 80.0% | **20.0%** |
| `qa-20261028-062905-095998` | 39 | 1 | **4** | 4 | **0** | 100.0% | **0.0%** |

逐條（`qa-20261025`）：`秋津駿馬`(PERSON/rigid)、`菜実ちゃん`(PERSON/rigid)、`豊葦`(PERSON/rigid)、
`鵠`(PERSON/rigid)、`Nice boat.`(**IDIOM/anchor**)。
`qa-20261028` 為前四條，**無 anchor**。

> **這是本量測最重要的發現**：`terms_in` 的匹配面是「各章首 3 段＋尾 2 段、每章 600 字上限」的
> **譯文**摘要，不是原日文。39 章合計只有 **3779 字**（每章平均 **96.9 字**，min 51／max 159），
> 日文 source 幾乎不會出現在中文譯文摘要裡 → 399 條池只有 **4～5 條（1.0%～1.3%）**命中。
> 兩份結果的實際注入池皆遠小於整池，「把 399 條全丟給 LLM」的情境在分塊路徑下**不存在**。

### 生產日誌對帳（不是估算，是實際送出的 prompt）

`llm_request_logs.jsonl` 內 `stage=ConsistencyChecker` 的兩筆請求，其【专有名词对照表】區塊
與上表**完全一致**：

| 日誌位置 | max_tokens | glossary 區塊條數 | 是否含 anchor |
|---|---|---|---|
| `…話/llm_request_logs.jsonl:2335`（1025 run） | 96089 | 5（含 `Nice boat. → 好船。(IDIOM…)`） | **是，1 條** |
| `…話/llm_request_logs.jsonl:3287`（1028 run） | 96152 | 4（全 PERSON） | 否 |

（1025 那筆的渲染**沒有** `【專名・譯法與所指必須一致】` 段標，因為 binding 分段渲染是 10-28 才
落地的 `669765c`；不影響池成員。）

---

## 3. Token 估算

`estimate_prompt_tokens(system, user) = ceil((len(system)+len(user))/1.4)`（`llm/budget.py:29,46`）。

### 3a. 實際注入池版（分塊路徑，＝現行真實成本）

| qa_id | 現行 | 只留 rigid | 節省 | 節省 % | chunk 數（現行→rigid） | **實測 `usage.json` prompt_tokens** |
|---|---|---|---|---|---|---|
| `qa-20261025-210956-344718` | 3932 | 3803 | **129** | **3.3%** | 1 → 1 | **3982** |
| `qa-20261028-062905-095998` | 3835 | 3835 | **0** | **0.0%** | 1 → 1 | **3958** |

「同分塊邊界只換子集」與「用 rigid 池重算分塊」兩種口徑結果相同（池縮小不足以改變切塊）。
估算 vs 實測誤差 −1.3% / −3.1%（估算為保守下界，方向正確）。

### 3b. 整池單請求版（假想口徑：把 399 條全部渲染進一次請求）

| 口徑 | 現行 | 只留 rigid | 節省 | 節省 % |
|---|---|---|---|---|
| `all_terms` 整池（399 → 80） | 29579 | 9020 | 20559 | **69.5%**（1028 run：29611 → 9052，69.4%） |
| `terms_active` 整池（legacy `_check_single` 口徑） | 29579 | 9020 | 20559 | 69.5% |

渲染字元數：`render_glossary(all_terms)` = **36620 字**；`render_glossary(rigid only)` = **7837 字**。
（對照：實際注入池渲染 = 714 字 / 533 字。）

> **口徑差異是本 child 的核心**：69.5% 的「節省」只在整池口徑成立；**實際分塊路徑的節省是
> 3.3% / 0.0%**。整池口徑只在 `config.llm.max_tokens is None`（legacy `_check_single`，
> `consistency.py:148-150,239`）時才會發生；repo 根 `config.yaml:28` 設了 `100000`，
> 而 `trans_novel/config.yaml` 的模板**沒有** `max_tokens`（默認 `None`，`config.py:172`）——
> 也就是說未設定的安裝會走 legacy 全池路徑。

---

## 4. 既有 issues 分類

分類規則（可追溯，腳本 `classify_issues`）：

1. **`exact`**：issue `detail` 內 `「…」` 引號片段與某條 `source` **完全相同**。
2. **`substring`**：`source`（長度 ≥ 2）以子字串出現在 `detail`。
3. **`alias_only`**：僅經 alias 命中（同 `terms_in` 語義），單獨列出、不作主要分類依據。
4. 主分類取 `exact` 優先、其次 `substring`；`binding_of(type)` 決定 `rigid_hit` / `anchor_hit`；
   無命中 → `non_glossary`。`type == "punctuation"` 另計。

### 4a. `qa-20261025-210956-344718`（8 issues）

| # | type | 分類 | 命中條目（source／type／binding） | 依據 |
|---|---|---|---|---|
| 0 | terminology | **rigid_hit** | `ヒワイセッツ`／GPE／rigid | `「ヒワイセッツ」` 引號完全相符 |
| 1 | terminology | non_glossary | —（`ココナッツジュース` **不在庫**，已驗證） | 章摘要比對 |
| 2 | terminology | non_glossary | —（`前／後` 不在庫；庫內僅 `三十路前`/`後背位`） | 結構問題 |
| 3 | terminology | **rigid_hit** | `豊葦`／PERSON／rigid（status=conflict）；alias 另命中 `菜実ちゃん`(rigid) | `「豊葦」` 引號完全相符 |
| 4 | terminology | **anchor_hit** | `Nice boat.`／**IDIOM**／**anchor**（status=conflict） | `「Nice boat.」` 引號完全相符 |
| 5 | terminology | non_glossary | — | 結構問題（章/話混用） |
| 6 | punctuation | non_glossary（標點） | — | 標點 |
| 7 | punctuation | non_glossary（標點） | — | 標點 |

### 4b. `qa-20261028-062905-095998`（8 issues）

| # | type | 分類 | 命中條目 | 依據 |
|---|---|---|---|---|
| 0 | terminology | **rigid_hit** | `豊葦`／PERSON／rigid（conflict）；alias 另命中 `菜実ちゃん` | `「豊葦」` 引號相符 |
| 1 | terminology | **rigid_hit** | `ヒワイセッツ`／GPE／rigid | 子字串（該條未加引號） |
| 2 | terminology | non_glossary | —（`ココナッツジュース` 不在庫） | 章摘要比對 |
| 3 | punctuation | non_glossary（標點） | — | 章節編號格式 |
| 4 | punctuation | non_glossary（標點） | — | 章/話混用 |
| 5 | punctuation | non_glossary（標點） | — | 前/後標記 |
| 6 | punctuation | non_glossary（標點） | — | 標點 |
| 7 | pronoun | **alias_only rigid**（`菜実ちゃん`／PERSON／rigid，經 alias `菜実` 命中；status=conflict） | 對照表 conflict 標注觸發的語氣一致性問題 | alias |

### 4c. 三類計數

| 樣本 | rigid 命中 | anchor 命中 | 非 glossary 來源 | 其中標點類 | alias-only rigid |
|---|---|---|---|---|---|
| `qa-20261025-…` | **2** | **1** | **5** | 2 | 0 |
| `qa-20261028-…` | **2** | **0** | **6** | 4 | 1 |
| **合計（16）** | **4** | **1** | **11** | **6** | **1** |

只看 `type == "terminology"` 的 10 條：rigid 4、**anchor 1**、非 glossary 5（其中 1028 #7 的
pronoun 另計為 alias-only rigid）。

**anchor 命中率**：
- 佔全部 issues：**1 / 16 = 6.3%**
- 佔 terminology issues：**1 / 10 = 10.0%**
- 佔「實際注入的 anchor 條目」：**1 / 1 = 100%**（1025 run 唯一被注入的 anchor 條目
  `Nice boat.` 就產出了 issue #4）

### 4d. 與 PRD 表格的差異（必須更正）

PRD「Why」的對照表第 15 列把「『Nice boat.』未譯」標為 **不在庫**、並據此宣稱
「6 條 terminology issue 中，錨定於 anchor 條目的為 0 條」。**實測相反**：

- `Nice boat.` **在庫**：`source='Nice boat.'`, `target='好船。'`, `type=IDIOM`,
  `binding_of(IDIOM)='anchor'`, `status='conflict'`。
- 它**就在 1025 run 的實際注入池裡**（見 §2 生產日誌），而 issue #4 正是「對照表規定『好船。』
  但正文保留英文原文」→ 這是一條**由 anchor 條目直接驅動的真實 issue**。
- 因此 anchor 命中數應為 **1/10 terminology issues**，不是 0。
- 若只留 rigid 池，該條目會從對照表消失，模型失去「對照表規定譯為好船。」這個依據 →
  **此 issue 會被抑制**（這是「kill anchor」在本樣本上唯一的可觀測代價）。

已驗證為**不在庫**的兩條：`ココナッツジュース`（庫內無任何含 `ココナッツ` 的 source）、
`前／後`（庫內只有 `三十路前`、`後背位`，非此語境）。

---

## 5. 匯總表

| 指標 | `qa-20261025-210956-344718` | `qa-20261028-062905-095998` |
|---|---|---|
| 章塊 / chunk | 39 / 1 | 39 / 1 |
| ledger | 100000 | 100000 |
| `all_terms` 池 | 399（rigid 80 / anchor 319） | 399（rigid 80 / anchor 319） |
| **實際注入池** | **5（rigid 4 / anchor 1）** | **4（rigid 4 / anchor 0）** |
| anchor 佔注入池 | **20.0%** | **0.0%** |
| 注入池 / 整池 | 1.3% | 1.0% |
| token（注入池，估） | 3932 → 3803（**省 3.3%**） | 3835 → 3835（**省 0.0%**） |
| token（注入池，實測） | 3982 | 3958 |
| token（整池單請求，估） | 29579 → 9020（省 69.5%） | 29611 → 9052（省 69.4%） |
| issues 總數 | 8 | 8 |
| rigid 命中 | 2 | 2 |
| **anchor 命中** | **1** | **0** |
| 非 glossary 來源 | 5（標點 2） | 6（標點 4）＋alias-only rigid 1 |

---

## 6. 對 PRD D2 判準的建議結論

**預先登記的判準**（PRD D2）：

- anchor 佔注入池 **< 50%**，或估算節省 **< 10%** → 建議 **kill**
- 節省 ≥ 20% 且 anchor 命中率低 → 建議 **go**
- 其餘區間：列數據請主上裁決

**量測結果落在哪一格**：以**實際注入池**（唯一在生產中發生的口徑）計算，

- anchor 佔注入池 = **20.0%** / **0.0%** → **兩個樣本都 < 50%**
- 估算節省 = **3.3%** / **0.0%** → **兩個樣本都 < 10%**

**建議：KILL。**

理由（依證據強度排序）：

1. **兩個預先登記的 kill 條件同時成立，且不是擦邊**：anchor 佔比只有 0%～20%（門檻 50%），
   節省只有 0%～3.3%（門檻 10%）。
2. **「整池 399 條注入」的前提在分塊路徑下不成立**：`terms_in` 的匹配面是 39 章 × 平均 96.9 字
   的譯文摘要（合計 3779 字），命中 4～5 條。生產日誌（`llm_request_logs.jsonl:2335,3287`）證實
   實際送出的對照表就是 4～5 條。要省的那 20559 tokens **從來沒被花過**。
3. **anchor 命中率不是「低」而是「小樣本全中」**：唯一被注入的 anchor 條目（`Nice boat.`）
   產出了 1 條真實 issue。以「注入的 anchor 條目數」為分母，命中率 100%；豁免它等於直接
   丟掉一條現行可用的檢出。PRD 表格把該條誤判為「不在庫」，需更正（§4d）。
4. **1028 run 的改動效果為零**：注入池本來就 0 條 anchor，prompt 逐位元不變（3835 → 3835）。
5. **剩下的收益只剩「規則可追溯性」**（PRD 重定義後的第二個動機），而這是 prompt 語義議題，
   與本 child 的量測假設無關，且 PRD「不做」已排除改 `consistency_system` 文字。

**唯一可能翻案的口徑**：legacy `_check_single`（`config.llm.max_tokens is None`）——那裡
`terms_active()` 全 399 條整池注入，anchor 佔 79.9%、估算節省 69.5%，兩個門檻都會過。
但 (a) repo 根 `config.yaml:28` 已設 `max_tokens: 100000`，兩份觀測 run 都走分塊路徑；
(b) 該路徑在本樣本上**沒有任何 qa 記錄**（無 `result.json` 可驗證）。若主上要以此翻案，
需要先有 legacy 路徑的實跑樣本，否則只是換一個未驗證假設。

---

## 7. 可重跑命令

```bash
cd /Users/cnliu/project_cn/github.work.wenyi

# 主量測（唯讀、零 LLM；輸出 research/qa-pool-measurement.raw.json）
uv run python .trellis/tasks/10-28-qa-anchor-term-exemption/research/measure_pool.py

# 收尾驗證：不得有任何 state/ 或程式碼變動
git status --porcelain -- state trans_novel tests    # 應為空

# 生產日誌對帳（實際送出的 glossary 區塊）
grep -n "一致性审查员" "state/全裸が合法のセックス大国に来たのに_日本人のオタ入ってるむちむち眼鏡の女の子とだけセックスしまくる話/llm_request_logs.jsonl"

# 池大小快查（唯讀快照）
uv run python -c "
from trans_novel.glossary.store import GlossaryStore, binding_of
t=GlossaryStore.load_terms_readonly('state/全裸が合法のセックス大国に来たのに_日本人のオタ入ってるむちむち眼鏡の女の子とだけセックスしまくる話/glossary.db')
r=sum(1 for x in t if binding_of(x.type)=='rigid'); print(len(t), r, len(t)-r)"
```

---

## 8. 量測不確定性（誠實殘留）

1. **樣本量 n=2，且是同一本書的兩個章節快照**。另一本書（`那些年…`、`全人類が…`）沒有
   `qa/qa-*/result.json`，無法納入。跨書推論的置信度低。
2. **注入池對「章摘要取樣」極度敏感**：`_chapter_blocks` 只取每章首 3 段＋尾 2 段、上限 600 字，
   而此書章節 segment 數多（如 96 段），所以每章只取到 ~97 字。若某書章節段落較長，注入池會
   顯著變大（上限仍是 600 字/章）。**本樣本的「4～5 條」是此書結構的產物，不是常數**。
   未量測其他書的假想注入池（那些書沒有 qa 記錄，量了也是空想）。
3. **token 為 `estimate_prompt_tokens`（chars/1.4）估算**，非真 tokenizer；已用 `usage.json`
   實測值對帳（低估 1.3% / 3.1%），差值不影響結論方向。
4. **`qa-20261025-…/result.json` 有三份副本、只有 `.bak_apply_1026_0028` 的章節快照能重算其
   `chapter_digests`**。若改用現行目錄的章節重算，注入池會變成 4 條／0 anchor（即 1028 run 的
   數字）。本報告採用「digests 相符」的快照，並在 §0 明示。
5. **issues 分類依賴字串比對**：`exact`（引號內完全相符）優先；1028 #1 的 `ヒワイセッツ` 未加引號，
   只能靠 `substring`；1028 #7（pronoun）只經 alias `菜実` 命中 `菜実ちゃん`，已單列為
   `alias_only`，未計入 rigid/anchor 命中。若把 alias-only 也算成 rigid 命中，rigid 命中為 5
   而非 4，anchor 命中仍為 1。
6. **legacy 路徑（`max_tokens=None`）完全沒有實跑樣本**；§3b 的 29579/9020 是渲染估算，
   不是任何一次真實請求。
7. **`_split_chunks` 未觸發多塊**（3932/3835 ≪ 95904 budget）。若池變小導致少切塊的效應，
   在本樣本上**無法觀測**（本來就只有 1 塊）。
8. `state/` 內其他 `*.v*_bad` / `.before_speech_cleanup` 等目錄雖有 `manifest.json` 與 chapters，
   但**無 qa 記錄**，未納入量測。
