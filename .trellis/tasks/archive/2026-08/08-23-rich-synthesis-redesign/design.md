# Design — rich 字段結構化合成

## 1. 信息模型（病根）
當前 `illustrate_reference["breast detail"]` 為單一不透明字串槽位（`prompts.py:401`）；`_iter_leaf_values` 展 leaf `illustrate_reference.breast detail`；`_count_votes` 對整串 exact-match（`analyzer.py:214-233`）。複合事實（尺寸/顏色/乳暈/乳頭）被存成不透明句子，計票層無語義解析→全 1:1:1 平票→掉最長/LLM。這是信息模型錯誤，非閾值可修。

## 2. 目標資料流
```
逐章 cheap 抽 rich 字段（維持現狀，open-text）
終局 vote_merge_character/term:
  rich 字段 → 1 次 strong LLM 合成調用（複用既存）
     輸入: 逐章變體[] + sampling + 字段語意提示
     輸出: {sub_attrs:{size,color,areola,nipple,...}, conflicts:[...], evidence_refs:[ch]}
  host 驗證:
     - schema 白名單（子屬性鍵集）
     - source/canonical 不可變
     - 值為「不明」/空 → absence（不寫、讓位）
     - 畸形 dict → 回退 base 已知值
     - conflicts 固定 schema
```

## 3. 契約
### 3.1 合成輸出 schema
```json
{
  "sub_attrs": {"size": "...", "color": "...", "areola": "...", "nipple": "..."},
  "conflicts": [{"field": "size", "values": {"C cup": 4, "F cup": 1}, "evidence_refs": ["ch12"]}],
  "evidence_refs": ["ch3","ch7","ch12"]
}
```
### 3.2 矛盾 vs 未觀察
| 情形 | 動作 |
| 不明/空 | absence，不投票，讓位有值 |
| C杯 vs F杯 | 記 conflict + evidence_refs，不刪 |
| 男胸 vs 女胸 | 禁自動抹除，記 conflict |
### 3.3 章證據非獨立觀測（geju 級契約）
- 同 cheap prompt + 相鄰章重複描述 → 假多數。合成不得用靜態多數直接刪除少數。
- 性別/身體/時間演變字段：禁用靜態多數刪除，強制 conflict。
- 此契約寫入 design + 合成 prompt。
### 3.4 host 不計票
- `_resolve_votes` 僅用於 identity 離散字段（plurality + sampling + unresolved）。
- rich/open-text leaves 移出 `_resolve_votes`，改走 LLM 合成路徑。

## 4. 遷移
- 舊 `breast detail` 字串槽位：讀取相容，缺子屬性時回退原字串。
- digest 輸入含新結構；舊 analysis 容忍缺失。

## 5. 成本
- 複用既存 strong 合成調用（接近零新增）；不新增逐章抽取。

## 6. 測試
- 單元：合成輸出 schema 驗證、conflict 記錄、不明讓位、畸形回退。
- 集成：真實書重跑 → rich 字段結構化、無「信息量最大」、矛盾有 conflict。
