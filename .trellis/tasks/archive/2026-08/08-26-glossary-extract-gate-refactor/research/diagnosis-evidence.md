# 診斷研究：術語 source 展開 / target 非中文 事故（2026-08-26）

## 實證證據

### glossary.db 實測（書籍《全人類が全裸で…》）

```
リモコン      → テレビリモコン        provenance=auto status=conflict first_chapter=5
シャープペンシル → 原子筆（シャープペンシル）  ← 錯譯：自動筆≠原子筆
セックス     → セックス              type=術語 conflict
ノートパソコン  → ノートパソコン          conflict
部室        → 部室（サークル室）         conflict
舌         → 響舌                  （荒謬固定譯法）
おっぱい     → 大胸（乳首）
彼女        → 女孩兒
```

統計：全量 1806 條；status: ok=645 / conflict=112 / retired=1049；provenance 全部 auto。

### review 事故樣本（reviews/review-20260826-015632-414600/rounds/001/pre_arbitration_issues.json）

- issue r1-review-00002：「原文リモコン在對照表中固定譯法為テレビリモコン，譯文寫電視遙控器」→ reviewer 把**正確**譯文標成違例，因果倒置。
- 62+ 條中絕大多數 `"agent_fallback": true`，fallback_reason：unknown_evidence_ref / invalid_evidence_requests / completion_marker_not_last / invalid_new_issue —— review agent 大量違反輸出協議（獨立第二病，不在本 task 範圍）。

## 代碼根因（file:line）

1. **抽取 prompt 無原形禁令**
   - `trans_novel/agents/prompts.py:763-782` GLOSSARY_EXTRACTOR_SYSTEM；source 欄位 :781 只寫「原文词或原文称呼/固定表达」，無禁展開約束。
   - analyzer terms 欄位 :477、逐章版 :536 同樣無禁令（characters 欄位 :468 有「单一原文 token」範本句式可對齊）。
2. **閘門放水**：`trans_novel/glossary/store.py:146-158` `source_matches_text` CJK 子串匹配——擴寫形式章源文某處字面存在即過。
3. **PK 隔離**：`store.py:461-566` upsert_term 以 source 字串為 PK；テレビリモコン≠リモコン 不記衝突；extractor「沿用已有译法」（prompts.py:772-775）因 source 不同永不觸發。
4. **共用驗證入口**：`store.py:354-392` validate_term_input——target 假名閘門的插入點。

## PRAGMATIC_FAITHFULNESS 澄清（用戶猜測已反駁）

- `render()`（prompts.py:1065）對所有含 `$pragmatic` 佔位模板預設注入：REVIEWER_SYSTEM(:150)、REVIEW_AGENT_SYSTEM(:193)、ARBITER、POLISHER、GLOSSARY_EXTRACTOR(:778) 全有。
- **真正未注入的是 JA_PRAGMATIC**（prompts.py:56-72 定義；render():1067 預設空字串）。

## type 值現狀（白名單比對設計依據）

DB 實測 type 大小寫/語言混雜：`物品/ITEM/TERM/概念/術語/組織名/場所/SETTING`。設計取精確匹配白名單 `KEEP_JAPANESE_TYPES = {"口癖","擬音","術語"}`，不做 normalize（最小化修改；漂移風險由 prompt fixture 測試鎖定）。

## Deferred（記錄防丟）

- superstring-PK 合併語義（同詞變體歸併）
- 存量 112 條 conflict 清洗
- reviewer 協議錯誤（agent_fallback 氾濫）修復
