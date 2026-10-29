# PRD: 章節摘要 prompt 收斂——單一 digest 契約（razor 重構）

## Why（razor 審計結論，證據在 `.trellis` 本任務「Razor 審計」段與下列 file:line）

章節摘要（`chapter.meta["source_digest"]`）是**四個下游共用的事實載體**（translation 上下文、
editor-notes 進度判斷、book_synopsis 合成、標題批反查）。但它目前由**兩份互不相干的 prompt
契約**生產，且長度上限手寫三處，已實際漂移：

- A 主產出 `ANALYZER_CHAPTER_SYSTEM` + `_UNIFIED_DIGEST_FIELD`（`prompts.py:791-806`）：
  ≤400 字、含 per-pair 關係/性進度＋逐角色衣著/隨身道具狀態（10-29 第五輪新增）。
- B 備援 `CHAPTER_DIGEST_SYSTEM/USER`（`prompts.py` CHAPTER_DIGEST_*、`synopsis.py:22-35`）：
  **≤200 字、無進度、無衣著**、fast tier、`source[:8000]`。僅在 A 回空時觸發
  （`understanding.py:502/607`）。
- **漂移已實現**：本輪衣著/道具欄只進 A；B 一旦觸發，下游 editor-notes 直接失去進度與
  衣著欄（正是「已全裸卻寫裙子」類捏造的防治欄）。
- 名稱碰撞：`runstore.source_chapter_digest()`（`runstore.py:678-685`）是**內容雜湊**（快取
  有效性），與 `meta["source_digest"]`（LLM 散文）同名異義。
- 長度上限三處手寫：prompt 文案「≤400」、`analyzer.py:1515/1610` `[:400]`、B 文案「≤200」
  ＋`max_tokens=600`——本任務剛手改 300→400 三處，證明無單一 SSOT。
- 來源窗魔數：B `[:8000]`、fingerprint `[:8000]`、editor-notes 上下文 `[:12000]`。
- 儀式文字：「輸出 JSON 頂層**首欄**新增 digest」（`prompts.py:794`）無任何行為依賴。

## What（razor 判定 → 需求）

R1 **B 吃同一份 digest 契約**（Merge）：把 A 的 digest 規格抽成共用片段（長度＋情節推進＋
   登場人物處境＋per-pair 關係/性進度＋逐角色衣著/隨身道具狀態，條件閘＝含親密描寫的書），
   B 的 system 由「persona ＋ 同一片段」組成；B 保留單發、fast、`[:8000]` 的形狀（成本與
   前綴快取理由不變）。
R2 **單一長度常數**（Replace）：`DIGEST_MAX_CHARS = 400` 單一來源，同時供 A 文案、B 文案、
   `analyzer.py` 兩處截斷、B 的輸出截斷；`max_tokens` 依常數換算（不得小於現值裕量）。
R3 **同名異義改名**（Replace）：`runstore.source_chapter_digest` → 語義正確的名
   （`source_content_hash`），全庫呼叫點與測試同步；**不改** `meta["source_digest"]` 持久化
   key（已付費語料相容）。
R4 **條件句合併**（Merge）：`_UNIFIED_DIGEST_FIELD` 的兩個「若本章含親密或性描寫」條件句
   合成一句（同一閘、同一概念），刪結尾「略過以上兩項」。
R5 **刪儀式文字**（Delete）：「頂層首欄」→「頂層」。
R6 **來源窗具名**（Defer 統值、只抽常數）：`DIGEST_SOURCE_WINDOW = 8000`、
   `NOTE_CONTEXT_WINDOW = 12000`，值不變。
R7 **備援產出可觀測**：B 觸發時寫 `meta["source_digest_source"] = "fallback"`，A 成功寫
   `"analyzer"`（消費端行為不改，只讓「降級產出」可被看見）。

## 不做

- 不改 A 的單呼叫合併（digest＋證據同一次呼叫＝省一輪 token，Keep）。
- 不改三閘/白名單准入、`digest_only` F2 冪等、`action_fingerprint` 快取。
- 不改任何 digest **消費端**行為（translation 注入、editor-notes 注入、標題批反查、
  book_synopsis 合成邏輯）。
- 不動 editor-notes 的 preset/action_clause（上一任務 `ed107a3` 已定案）。
- 不統 E 的三個窗值（只抽具名常數）。
- 不為 prompt 新增專門單元測試檔（調度硬約束）；確定性邏輯（截斷/常數/標記）照常測。

## Acceptance（可觀測）

1. `uv run pytest -q` 全綠、`uv run ruff check trans_novel tests` 綠。
2. 確定性測試：
   - B 的 rendered system 含 digest 契約關鍵子串（進度、衣著/隨身道具、`≤400`），且
     `≤200` 字樣消失；
   - `DIGEST_MAX_CHARS` 同時驅動 prompt 文案與 `analyzer` 截斷（把常數改成小值時截斷長度
     跟著變）；
   - `source_content_hash` 改名後 runstore 快取有效性測試全綠；
   - fallback 分支寫入 `source_digest_source="fallback"`、主路徑寫 `"analyzer"`。
3. 實測（低成本）：對 ch12 源文跑一次 `synopsizer.digest_chapter`（fast tier，~1k tok），
   檢查輸出 ≤400 字且**是否含**衣著/進度欄——如實記錄；不含則記為 falsifier 觸發
   （B 單發形狀撐不起結構化內容 → 依 design 的退路：B 標記 degraded、editor-notes 端不吃
   fallback digest，該退路需另案）。
4. spec 同步：`prompts-conventions.md` §28（進度感知注入段）記錄單一 digest 契約、
   `DIGEST_MAX_CHARS`、fallback 標記；`index.md` 掛行。

## 邊界與風險

- R3 改名會動到 `runstore` 快取有效性語義周邊；風險＝漏改呼叫點。護欄＝grep 全庫＋既有
  runstore 測試（0-request 續跑契約）。
- B 的 fast tier 對結構化內容的服從度未證；R1 只保證「契約同源」，不保證輸出等質（實測
  第 3 條驗）。
- `book_synopsis` 吃 400 字 digest（原 200）→ 合成 prompt 變大；本任務只記錄成本，不改。

## 增補（2026-10-29 主上裁決：篇幅各自 400）

主上原話：「本章故事情結 summary 篇幅 400／PER major chapter state + output summary 篇幅各自
400（路人不用）」。落地＝**兩欄各自獨立預算**，取代原本單一 400 字 digest 內混寫：

- `digest`（情節梗概）≤ `DIGEST_MAX_CHARS`=400
- `state`（章節狀態：關係/性進度＋**主要角色**衣著/道具；路人與一次性登場者不記）≤
  `DIGEST_STATE_MAX_CHARS`=400
- 「只寫原文明寫的狀態；原文沒寫的（如是否重新穿戴）寫『未述』，不得推斷補齊」

連帶：`meta["source_state"]` 新鍵、`EditorNoteContext.state` → 生成 prompt【本章狀態】區塊、
備援 `digest_chapter` 改 `_ask_json` 回 `(digest, state)`、`preparation`/`understanding`
解包更新。

## 實測（fast tier 備援，ch12，三次迭代如實記錄）

1. 首跑：400 字截斷在清單中段、**缺衣著欄**（falsifier 觸發）。
2. 加「純散文、不用清單」：衣著欄出現，但仍被 400 截斷（尾段狀態被切掉）。
3. 加「情節段 ≤250 字、留篇幅給狀態欄」＋字形純化修復：無簡體殘留。
4. 拆兩欄 400/400 後：digest 283–315／state 223–346，**路人/老嫗不入 state**。
5. 補「未述」規則後：state 明確標示「原文未述」並區分推斷與明寫（不再斷言「已重新穿戴整齊」）。

falsifier 結論（如實）：備援 fast tier 對「結構化欄位」的服從度不穩（首跑缺欄），已由
①同源契約 ②純散文/篇幅預算規則 ③`source_digest_source` 標記 三層緩解；若要硬保證，
需另案讓 editor-notes 不吃 fallback digest。

## 更正（2026-10-29 主上澄清：400 是逐項預算，不是整章上限）

主上原話：「not per chapter summary limit to 400」。修正落地：

- `digest`（本章故事情節 summary）＝**一項** 400 字。
- `state`＝**逐主要角色**物件 `{角色名: 狀態}`，**每個角色各自** 400 字；整章**不設總量**
  （N 個主要角色 = N × 400 額度）。路人、一次性登場者不記。
- 每角色狀態內容＝關係/性行為進度＋該角色衣著/道具；只寫原文明寫，沒寫寫「未述」。
- 落盤 `meta["source_state"]` 為 dict；editor-notes 渲染為逐角色行。

實測（ch12 備援 fast tier，per-character 契約）：digest 295 字；state `{駿馬:145, 菜實:181}`；
路人/老嫗未成角色條目；兩人衣著細節皆如實寫「原文未述」。
