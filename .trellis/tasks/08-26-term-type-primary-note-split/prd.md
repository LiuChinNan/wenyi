# 術語 type 拆分為 type_primary + type_secondary 全鏈路接線

## 背景（實證）

Prompt 已要求 LLM 輸出 `type_primary` + `type_secondary`（`trans_novel/agents/prompts.py:478`，08-23 commit `8b293ab`），但下游完全未接線：

- `glossary/extractor.py:207` 只讀 `d.get("type")`，新欄位在 parse 階段被靜默丟棄。
- `GlossaryTerm` dataclass（`store.py:221-234`）無這兩個欄位。
- SQLite glossary 表無對應欄位。
- `analyzer.py:38` `_TERM_FIELDS` 同樣只認舊五欄。

實證：新版 state `term.json`（寫於 08-26 18:22，晚於 prompt 提交）全部 189 條僅有 `{source, target, reading, type, note}`，且 `type` 值為舊式自由發揮（`SETING/TERM`、`TERM/CONCEPT`、`術語`、`物品`…混雜），非受控詞表。LLM 產出被丟棄，違反「LLM 輸出保護」精神。

### 附帶實證：term `note` 內容錯誤

新版 term.json 的 `note` 被章節劇情敘事污染，不是術語本身的語義解釋。實例（ゼミ條目）：

> 「波多江在研討組中、被NTR的一方（看女友被波多江和梅屋敷刺激）；在教室中全裸坐在教卓附近的座位、被要求「不要看」但波多江一直看、下腹的「ジンジン」熱、在教室裡被要求「不要看」但波多江一直看」

問題：(1) 內容是角色/劇情分析（波多江的行為），非「ゼミ＝大學研討課」的術語解釋；(2) 同句重複出現（歸併/合成時拼接痕跡）。

根因：
- `_ANALYZER_ENTITY_FIELDS`（prompts.py:478）中 characters 的 `note` 有完整填寫指令（性格/口癖/敬語…），但 terms 的 `note` 是空字串 `""`——**零約束**，LLM 自由發揮塞入劇情證據。
- `VOTE_MERGE_TERM_SYSTEM`（prompts.py:687）對 `note` 只說計票歸併，未定義「必須是術語本身語義」契約，也未禁止劇情敘事與重複拼接。

### 附帶實證 3：`type` 全被「術語」吃掉，無 NER 分類

新版 term.json 大量日常物件被歸為泛型「術語」：

```json
{"source": "冷蔵庫", "target": "冰箱", "type": "術語", "note": "与野が冷蔵庫の中を物色する"}
{"source": "シンク", "target": "洗滌槽", "type": "術語", "note": "シンクには洗い物が溜まりっぱなし"}
```

冷蔵庫/シンク 應為 `type_primary=ITEM`（非 NER 詞表）+ `type_secondary=家電/廚房設備` 等子類型。根因同上：舊 `type` 指令主導 + extractor 預設值 `"术语"` 兜底，受控詞表從未真正生效。

### 附帶實證 4：`target` 帶日文——analyzer 路徑繞過假名閘門

```json
{"source": "チ×ポ", "target": "チンコ（陰莖）", "reading": "チ×ポ（ちんこ／チンコ）", "type": "身體部位", "note": "..."}
```

`store.py:546` 已有閘門：target 含假名且 type 不在 `KEEP_JAPANESE_TYPES`（僅「口癖」）→ `validate_term_input` 拒收。但此條目仍存在於 term.json——因為**逐章 term.json 由 analyzer 路徑寫入，不經過 glossary store 的 validate 閘門**；閘門只護住 extractor→db 路徑。「身體部位」若走 db 閘門會被拒，但 analyzer 路徑完全繞過。

## Goal

讓 `type_primary` / `type_secondary` 從 prompt → 解析 → 資料模型 → DB → 下游消費全鏈路打通；LLM 回傳的類型資訊不再於 parse 階段丟失。

## Requirements

1. **解析端**：extractor 與 analyzer 的術語解析須讀取 `type_primary` / `type_secondary`；缺 `type_primary` 時回退既有 `type` 值（舊輸出相容）。
2. **資料模型**：`GlossaryTerm` 新增 `type_primary: str = ""`、`type_secondary: str = ""`；`from_row` 對應還原。
3. **持久化**：glossary.db 以 `_add_col_if_missing` 向後相容遷移新增兩欄；upsert 讀寫涵蓋新欄。
4. **建構點傳遞**：所有 `GlossaryTerm(...)` 建構點（orchestrator ×2、cli、refiner、analyzer ×2、extractor）保留/傳遞既有值，不得洗掉已入库的 `type_primary`/`type_secondary`。
5. **Prompt 收斂**：`prompts.py:478` 移除或整併舊 `"type":"地名/组织/术语。"` 指令，避免雙來源矛盾；`type_primary` 為 SSOT。
6. **term note 契約**：為 terms 的 `note` 補上明確填寫指令——必須是「該術語本身的語義解釋/指涉對象說明」（它是什么、在本书中指什么），禁止填角色行為、劇情敘事、章節事件；歸併（VOTE_MERGE_TERM）時同樣受此契約約束，且不得輸出重複拼接語句。
7. **舊資料相容**：既有 glossary.db / term.json 不需遷移重跑即可繼續運作（`type` 欄位與行為不變）。
8. **假名閘門補洞**：target 假名閘門（`KEEP_JAPANESE_TYPES`，僅口癖）的判定基準隨方案 A 遷移到 `type_primary`/`type_secondary` 詞彙；analyzer→term.json 寫入路徑對 target 套用同一結構性閘門（SSOT 鍵例外，符合 LLM 輸出保護），不留繞過缺口。

## 不做（Out of Scope）

- 不重跑/回填既有 state 的 term.json 或 glossary.db 歷史資料。
- 不改 term.json 的匯出格式契約以外之物（是否導出新欄位見 design 決策）。
- 不動 style 投票、canonical 投票、polish 等無關路徑。
- 不擴充 type_secondary 的受控子類型詞表內容（沿用 prompt 現有列舉）。

## Acceptance Criteria（可觀測）

- [ ] `uv run pytest` 全綠；`uv run ruff check .` 通過。
- [ ] 單元測試：fake provider 回傳含 `type_primary`/`type_secondary` 的抽取結果 → GlossaryTerm 兩欄正確賦值；缺 `type_primary` 只有 `type` → 回退賦值。
- [ ] 舊 glossary.db（無新欄）開啟後自動補欄，既有資料可讀（from_row 不炸）。
- [ ] `render('glossary_extractor_system', src='ja')` 不再含舊 `"地名/组织/术语"` 字面指令（或已標 deprecated 並指向 type_primary）。
- [ ] merge/refiner/orchestrator/cli 各建構點：以「既有條目已有 type_primary → 合併後仍在」的測試證明不被洗掉。
- [ ] `render('glossary_extractor_system', src='ja')` 與 ANALYZER schema 的 terms 條目含 note 填寫契約（術語語義解釋、禁劇情敘事）；VOTE_MERGE_TERM_SYSTEM 同步。
- [ ] 實測驗收：對新版 state 重跑至少一章的術語抽取 + 歸併，抽樣 10 條 note——每條都是術語語義說明，無角色行為敘事、無同句重複。
