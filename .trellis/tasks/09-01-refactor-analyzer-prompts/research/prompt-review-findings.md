# Prompt 審查發現：Analyzer 分析提示詞（書級 + 逐章）

> 來源：2026-09-01 對 `state/全人類が…_All/llm_prompts.jsonl`（6+2 筆審計記錄，132KB）
> 與 `trans_novel/agents/prompts.py`（1220 行 SSOT）的逐行審查。
> 審查方法：第一性原則 + 對抗性審查（假病灶已排除）+ razor。
> 本檔為 design/implement 的證據基礎；錨點全部可複查。

## 1. 全景

- `llm_prompts.jsonl` = LLM I/O 審計日誌（`runstore.py:557`，f580f9c 落地），非配置。
- prompt SSOT = `trans_novel/agents/prompts.py`；本任務範圍內的模板：
  - `ANALYZER_SYSTEM` / `ANALYZER_USER`（書級樣章分析，prompts.py:546-577）
  - `ANALYZER_CHAPTER_SYSTEM` / `ANALYZER_CHAPTER_USER`（逐章證據，prompts.py:583-622）
- 共享塊：`_ANALYZER_IDENTITY`(:470)、`_TERM_TYPE_GUIDE`(:478)、
  `_ANALYZER_ENTITY_FIELDS`(:513)、`_ANALYZER_BILINGUAL_POLICY`(:529)、
  `_ANALYZER_FILL_RULE`(:537)、`$target_rules`（`_target_rules_text` :1102，語言對 SSOT ✓）。
- 呼叫面：`analyzer.py:500/504`（書級）、`analyzer.py:604-608/672-675`（逐章，cheap tier，
  EmptyContentError 對半窗口重投）、`understanding.py:344-421`（wave 快照 known_context）。
- 指紋：`understanding.py:96-99,123-150` — action fingerprint 含**完整 rendered system prompt**
  → prompt 一改，全部逐章分析失效重算（預期成本，非意外）。

## 2. 病灶清單（範圍內）

### P0 直接 bug

| # | 病灶 | 錨點 |
|---|------|------|
| A1 | 書級/逐章 system 尾端 `_ANALYZER_BILINGUAL_POLICY` 與 user 尾端（經 `_ANALYZER_FILL_RULE`）**雙重注入全文**——spec §5 明文要求雙端，但全文重複 ~600 字/次；可評估 user 端改短提醒（需 spec 修訂+回測 08-28 失效模式） | prompts.py:568,600,540 |
| A2 | `_ANALYZER_ENTITY_FIELDS` 把 60–200 字規則塞進 JSON 字串值（source 欄禁令、breast_detail 杯數對照表）；範例值「金髮、豐盈波浪」有被照抄風險 | prompts.py:514-523 |
| A3 | 術語收錄**三層規則無優先序**（核心測試 vs 必收 vs 排除），R-18 性語彙「必收」與「不需裁決不收」邊緣衝突；「否（罕見但譯者無歧義者仍不收）則不收」語病 | prompts.py:588-594 |
| A4 | `_ANALYZER_FILL_RULE`「每一欄都要填」+「盡量找全，寧缺毋濫」自相矛盾，逼出「不明」垃圾/捏造壓力 | prompts.py:538-539 |
| A5 | 簡繁混雜：「术语字段说明」（簡）vs「術語 type 分類指南」（繁）同 prompt 共存 | prompts.py:549/597 vs 478 |
| A6 | persona + 咒語：「守序中立陣營」（D&D 詞，無語義）、「用第一性原則、對抗性審查、思維鍊推理來」20+ 處；全檔 persona 手抄 18 處變體 | prompts.py:470-473 等 |

### 範圍外但相鄰（留後續 task，本任務不動）

- `CHAPTER_DIGEST_SYSTEM:999`「守序中立陣營的守序中立陣營的」重複（實測已進生產，audit rec1）。
- `VOTE_MERGE_CHARACTER_SYSTEM:713` schema 帶 terms 陣列（host 只解析 `_CHARACTER_FIELDS`，
  analyzer.py:908-910，白燒 token）；:707 `"dimension"` vs :715 `"key"` 命名撞車；:707 舊格式
  雙接受鷹架；:702-703 責任邊界（host 已算 resolved �令模型全量重做計票）。
- `CANONICALIZE:668` 示例把中文譯名當 canonical；`$speech_marks_rule` 無 render 預設（:669）。
- merge tier 註解 strong 實跑 cheap（analyzer.py:898 vs prompts.py:697 註解）——行為變更，另議。

## 3. 對抗性審查排除的假病灶

- 雙語政策雙端注入：spec §5/§6 刻意冗餘（08-28 事故緩解），非 bug。
- `$target_rules` 位置：c96139a 已修出花括號，audit 實測正確。
- audit 缺【已累积知识】section：掃描 regex 40 字上限漏掃長 header，誤報。
- 白名單閘 `_ANALYSIS_TOP_LEVEL_KEYS`（analyzer.py:52-57）+ tests/test_analyzer_whitelist.py：
  09-01 事故正確收口，保留。

## 4. 硬約束（不可違背）

1. **輸出 JSON 鍵契約不變**：`normalize_chapter_evidence`（analyzer.py:434）三閘 +
   `_ANALYSIS_TOP_LEVEL_KEYS` 白名單 + 下游 `vote_merge_character` 的
   `_CHARACTER_FIELDS`/`_RICH_FIELD_SET` 解析全依賴現鍵名。
2. **Sexual Script Theory rich 欄位一字不丟**（主上指令，prompts.py:509-512 註解明載
   「勿再刪減」）；逐章證據是歸併層 rich 欄位的資料來源，刪欄位=斷資料流。
3. 雙語政策 system+user 雙端保留（spec §5 Convention「Common Mistake」節）。
4. `$target_rules` 只能佔位注入，禁硬編碼語言規則（spec §6）。
5. JSON 示例花括號內只准 JSON 欄位（spec §8；守卫 tests/test_glossary.py::
   test_analyzer_json_examples_are_valid_json）。
6. persona 開頭恰好一句身份句（spec §3 驗證腳本）。
7. 模板對任意 src/tgt 成立；常量內禁 `$` 佔位殘留（spec §2 safe_substitute 單趟）。
8. LLM 輸出保護：不得因長度丟棄 LLM 回傳（llm-output-preservation.md）。

## 5. 重構方向（design 輸入）

- **分層組裝**：persona 常數歸一；schema 骨架（短欄位提示）與規則塊（編號條列，JSON 外）分離。
- **術語收錄單鏈**：一句話顯式優先序「裁決需求 > 白名單必收 > 黑名單排除」，替換三層疊加。
- **fill rule 修訂**：刪「每一欄都要填」，改「有據則填、無據留空/不明；寧缺毋濫」單一準則。
- **rich 欄位保留但呈現重構**：欄位說明從 JSON 值內挪到【欄位規則】塊；杯數對照表外移。
- **簡繁統一繁體**（target 語言即繁體，指令同語言）。
- `_ANALYZER_ENTITY_FIELDS` 拆 `_CHARACTER_FIELDS_SCHEMA` + `_TERM_FIELDS_SCHEMA`，
  merge 族以同兩塊重組 → rendered byte-identical（範圍外模板零變更可選）。

## 5b. 歸併機制現狀（2026-09-01 補充實測，C2 證據基礎）

- **host 確定性子鍵合併已存在但只覆蓋 3 個欄位**：`_CHARACTER_IDENTITY_FIELDS =
  (target, reading, gender)`（analyzer.py:64）為投票權威；`_CHARACTER_FIELDS` 其餘
  全部屬 `_RICH_FIELD_SET`（human/age/note/sexual_*/illustrate_reference，
  analyzer.py:65-78）。
- **rich 欄位被排除在 host 計票之外**：`_is_rich_leaf`（:108-111）在 `_count_votes`
  （:355-356）直接 skip——這是 08-21-canonical-dealias-majority-vote/design.md 的
  既有決策（「rich open-text 字段不参与 host MAJOR VOTING 计票…由 LLM 结构化合成，
  投票结果仅兜底」，design.md 3.4）。
- **vote_merge_character 實際資料流**（analyzer.py:886-940）：LLM 輸出為主；
  resolved 投票只覆寫 identity 三欄；rich 欄位 = `_parse_rich_field(LLM整包, base)`
  整包採用（:927-931），host 只驗形狀不驗內容 → **merge by subkey 對 rich 欄位
  實際上不存在**。主上觀察「YOUR MERGE seems no merge by subkey」實證成立。
- **平票/無值落點**：`_resolve_votes`（:365-405）多數 → 抽樣 tie-break → unresolved
  交 LLM；`_identity_conflicts`（:114-138）記入 canonical.json["conflicts"]。
- **digest 閘已存在**：證據不變 → `bible_merge_skipped`（understanding.py:1242-1245，
  零 LLM）；`vote_merge_style` 同款（:1354-1356）。
- **推論**：C2 的「merge by subkey」= 把 per-leaf-key 確定性組裝延伸到 rich
  sub_attrs（逐槽取值、衝突記錄/最小 LLM 裁決），VOTE_MERGE_* 從「全量重做」
  裁減為「僅 unresolved 裁決」；08-21 決策的 rich 排除條款須標 DEPRECATED
  （不刪歷史，附 Deprecated by 指向）。

## 6. 測試與守卫盤點（現狀）

- tests/test_glossary.py：`test_analyzer_json_examples_are_valid_json`、
  `test_producer_prompts_have_target_rules`、模板清單引用（:710-717）。
- tests/test_term_type_guide.py、test_analyzer_recovery.py、test_style_vote.py、
  test_canonical_vote.py、test_evidence_merge.py、test_bilingual.py、
  test_analyzer_whitelist.py（3 用例）。
- 重構後全部須綠；render 冒煙新增斷言：無裸 `$`、身份句恰 1、無重複 persona 片段。
