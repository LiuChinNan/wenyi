# Design: zh_TW 標點規則落地

## 邊界

- 改 `trans_novel/postprocess/punct.py`、`trans_novel/agents/prompts.py`、3 個呼叫點 import/名稱、相關測試。
- 不改 assemble / glossary / state schema；不動 `state/` 歷史語料（R4 只排查）。

## 契約

### 1. postprocess（新規則，TW 為唯一規則）

`normalize_zh` / `normalize_zh_segments` 行為重定義（名稱擇一：就地重定義並更新 docstring，不改名——呼叫點 3 處 + 測試引用，改名是純 churn，故保留名稱、docstring 註明「zh_TW 慣例」）：

| 輸入 | zh 舊行為 | TW 新行為 |
|---|---|---|
| 「」『』 | → “” ‘’ | **保留**（正典） |
| “” ‘’（彎） | 保留 | → 「」『』 |
| " '（直） | 按序配對 → “” ‘’ | 按序配對 → 「」『』；撇號 ’ 保留 |
| 半角 ,.!?:; 緊鄰 CJK | → 全形 | 同（，。！？：；） |
| ... / 。。。 / ・・・ / … | → …… | 同 |
| -- / — | → —— | 同 |

續段 cont 狀態傳遞、普通段不污染下段的設計照舊；`double_open`/`single_open` 語義不變（只是目標引號字形不同）。

### 2. prompts 分流

- `PUNCT_RULE_TW`（新常量，全繁體文案）：保留輸入標點結構（位置/層級/數量/配對/重複）；引號正典 「」『』；句讀 ，。！？：；、；省略號 ……；破折號 ——；禁半角與英式直引號。
- `PUNCT_RULE` 還原為純簡體大陸版（修掉現今生成的混體；原判「重複逗號」經實作核對不成立——`；、，` 是清單後接子句的句讀逗號，保留）。

> 更正記錄（2026-10-27）：原設計誤判 line 35 的 `、，` 為重複逗號缺陷。實際語義為「句讀用 ，。！？：；、」清單後以 `，` 接下一子句，屬正常標點。TW 版同步採相同結構。
- `render()`（prompts.py:1506-1510）：`punct_rule` 由 `langprofile.is_tw_target(tgt)` 分流：

```python
kwargs.setdefault(
    "punct_rule",
    PUNCT_RULE_TW if langprofile.is_tw_target(tgt) else PUNCT_RULE,
)
```

`TARGET_ZH_TW_RULE` 已有同型分流，模式一致。

### 3. 注入審查（R3）

以 `_DEFAULTS` 模板清單為母集，grep `$punct_rule` 與標點相關文案（引號/省略號/破折號/「不能遺漏」類指令），產覆蓋表至 `research/punct-rule-coverage.md`。裁決三類：有佔位 / 補佔位（限標點敏感產文模板）/ 豁免（非產文模板：schema、驗證、工具型）。補佔位走與現模板相同的注入路徑（`kwargs.setdefault` 已有值，模板加 `$punct_rule` 即生效）。

### 4. R4 根因排查（唯讀）

資料源：`state/<book>/` translation_history / llm_prompts jsonl、review-fix 記錄。定位手法：對同一 seg 在各階段快照中比對引號存在性，找出第一個「quotes 變不見」的階段。禁止以空想錯誤參與決策：每個指控附 file:line 或實測輸出。

## 取捨

- **不改名、重定義行為** vs 改名：後者 diff 大、呼叫點+測試全動，違最小修改；名稱 `normalize_zh` 語義模糊但 docstring 釐清。風險：未來若真有 zh 簡體 target 需求，需再拆雙函式——屆時再拆（YAGNI）。
- **反轉彎引號→「」**：既有語料中有 “” 的段落重跑 postprocess 會被收斂成 「」（幂等複跑行為改變）。這是符合 R1 的預期行為；重跑語料需主上另行確認，本 task 只改規則。

## Rollback

單一 commit 範圍；revert 即回滾。無 schema / state 遷移。
