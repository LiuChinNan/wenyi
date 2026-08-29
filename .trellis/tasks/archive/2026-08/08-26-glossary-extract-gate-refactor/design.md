# 技術設計：抽取 source 原形禁展開 + target 中文閘門

## 邊界與資料流

術語入庫路徑（兩條，終點相同）：

```
Analyzer（書級/逐章）──┐
                      ├──> GlossaryStore.upsert_term ──> glossary.db
GlossaryExtractor（批後）─┘
        ▲                    ▲
   prompts 約束          validate_term_input / validate_term_claim
  （軟性，LLM 自律）      （硬閘，deterministic）
```

設計原則：**prompt 是第一道防線（引導），代碼閘門是最後防線（保證）**。只靠 prompt 會重演本次事故；只靠閘門會浪費 LLM 產出。

## 決策 1：target 假名閘門放在 `validate_term_input`

- 位置：`trans_novel/glossary/store.py:354-392` `validate_term_input`——所有寫入路徑（extractor/refiner/manual upsert）的共用入口，單一 choke point。
- 邏輯：
  - 新增模組級常量 `KEEP_JAPANESE_TYPES`（store.py，靠近 `_MAX_TERM_LEN`）：白名單集合，初值 `frozenset({"口癖", "擬音", "術語"})`。
    - 依據：實測資料中 `セックス→セックス（type=術語）` 屬作者風格保留日文（status=conflict 主因是後續覆寫，非保留本身）；擬聲/口癖類常需保留日語語感。白名單值可在 review 時調整，屬參數非結構。
  - 新增 helper `_contains_kana(text) -> bool`：正則 `[ぁ-んァ-ンヴ]` 命中即 True。**不含長音符「ー」**（中文破折號/外來語中文寫法可能誤傷，且單獨「ー」無假名語義）。
  - `validate_term_input` 內：target 含假名 且 type 不在白名單 → 回傳驗證錯誤（沿用既有錯誤回報形態，不拋例外中斷管線——對齊 Agent 契約「失敗回退預設值」）。
- 不動 `source_matches_text`：子串匹配是「發生性證據」的正確職責；「是否原形」交給 prompt + 下游 conflict 標記，不在匹配函數裡混語義。

## 決策 2：prompt 約束措辭（三處）

1. `GLOSSARY_EXTRACTOR_SYSTEM` source 欄位（prompts.py:781）：
   > `"source":"原文词或原文称呼/固定表达"` 改為含約束版本：
   > 「source 必须为该词在【本章原文】中【字面出现】的单一原形 token；严禁展开简称/缩写（如 リモコン 不得写成 テレビリモコン）、严禁添加前缀或修饰语、严禁括号/斜杠拼接别称」
2. `GLOSSARY_EXTRACTOR_SYSTEM` 抽取原則段（prompts.py:772-775）：加 target 規則：「target 必须为台湾繁体中文惯用译法；仅当类型属于保留日文类（口癖/拟音/术语）时可保留日文写法」。
3. analyzer terms source 欄位（prompts.py:477、逐章版 :536）：補同款「单一原文 token、禁展开」短句（characters 欄位已有範本句式可對齊）。

注意：E501 對中文 prompt 字面量豁免（ruff config），長句可行。

## 決策 3：白名單類型字串的現實校正

DB 實測 type 值大小寫/語言混雜（`物品/ITEM/TERM/概念/術語/組織名`）。閘門比對採 **精確匹配白名單集合**，不做 normalize——理由：type 由 extractor prompt 產出，若模型輸出 `term` 小寫而漏過閘門，屬 prompt 問題，由測試 fixture 固定行為即可；引入模糊 normalize 會擴大修改面（違反最小化）。design 記錄此取捨。

## 取捨與風險

| 取捨 | 選擇 | 代價 |
|---|---|---|
| 閘門位置 | validate_term_input 共用入口 | manual/refine 路徑也被擋——可接受，白名單可放行 |
| 假名判定 | 不含「ー」 | 純「ー」target 漏網——極罕見，接受 |
| 白名單比對 | 精確匹配 | type 大小寫漂移漏網——由 fixture 測試鎖定 prompt 輸出格式 |
| superstring 合併 | deferred | 同義變體仍可能新增 PK——第二期再議 |

## 相容性 / 回滾

- 新閘門只影響**新寫入**；既有 DB 不動（存量清洗為 non-goal）。
- **2026-08-26 實作後修正（主上裁示 A）**：原白名單 `{口癖,擬音,術語}` 有死條目/瓦解問題——`validate_term_claim` 把 物品/ITEM/TERM/術語 歸一化為「术语」，白名單含「术语」會放行事故案例。定案改 `KEEP_JAPANESE_TYPES = frozenset({"口癖"})`；錯誤形態沿用既有 `raise ValueError`（design 原寫「回傳不拋例外」與代碼實態不符，已按現狀對齊）。詳見 spec glossary-guidelines.md §11。
- 回滾＝還原 prompts.py 三處字串 + store.py 一個函數內分支 + 常量，無 schema 變更、無遷移。
