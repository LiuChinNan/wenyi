# 技術設計：潤色帶索引輸出契約

## 邊界

只動潤色鏈路：`trans_novel/agents/polisher.py`（校驗 + 恢復）、
`trans_novel/agents/prompts.py`（6 個模板：POLISHER_SYSTEM/USER、
POLISHER_EXPAND_SYSTEM/USER、POLISHER_DRILL_SYSTEM/USER）、
`tests/test_polisher_modes.py`。不動 `llm/json_parser.py`（`parse_json_loose`
本就返回任意 JSON 值）、不動 orchestrator、不動其他 agent。

## 新契約

輸入側不變：`prompts.numbered(targets)` 仍以 `[i] 段文` 編號呈現。
輸出側從純數組改為索引對象數組：

```json
{"polished":[{"i":0,"text":"第0段"},{"i":1,"text":"第1段"}]}
```

### 校驗規則（_rewrite_once，全部本地、無額外 LLM 呼叫）

| 檢查 | 失敗錯誤碼 | 可恢復？ |
|---|---|---|
| `data.polished` 非 list | `polished_mismatch`（detail="items 非 list"） | 糾偏重投 |
| 元素非 dict / 缺 `i` / `i` 非整數 / 缺 `text` / `text` 非字符串 | `invalid_polished_item`（detail 帶具體 index） | 硬拋 |
| `text` 去空白後為空 | `empty_polished_item`（detail 帶 index） | 糾偏重投 |
| 索引缺漏或重複（集合 ≠ {0..n-1}） | `polished_mismatch`（detail 列出缺/重索引） | 糾偏重投 |
| 全部通過 | 按 `i` 升序排序，返回 `[text, ...]` | — |

理由：
- 缺/重索引 = 段合併/漂移的結構性痕跡，與 mismatch 同族 → 可糾偏。
- `i`/`text` 型別錯 = 模型連協議都沒遵守，值不可信 → 硬拋（維持非靜默契約）。
- 錯誤碼沿用既有 snake_case，不新增錯誤碼；細節走 `detail=`（spec/error-handling.md 約定）。

## 恢復策略（_adaptive 重寫，淨刪代碼）

```
try 初投
except PolisherError:
    invalid_polished_item        → 硬拋
    len(targets) <= 1            → 硬拋
    已糾偏 < MAX_RECOVERY_ROUNDS → 整批糾偏重投（depth+1 遞歸，上下文不變）
    否則                          → 硬拋
```

- **刪除拆半遞歸**（主上定案：不縮小上下文）。`polish_chunk_split` 事件隨之消失。
- **修 depth bug**：糾偏重投遞歸時傳 `depth=depth+1`，`MAX_RECOVERY_ROUNDS=2`
  名實相符（每節點最多初投+2 次糾偏 = 3 次呼叫）。
- 成本上限：單子批最壞 3 次 LLM 呼叫（原拆半路徑最壞 73 次）。

## _corrective_note 調整

回灌內容改為：失敗原因 + detail（如「缺少索引 [7]」「第 24 段 text 空白」）+
模型實際返回的 JSON excerpt（沿用 2000 字截斷）+ 正確形狀示例
`{"polished":[{"i":0,"text":"…"},…]}` 與「索引必須恰為 0..n-1」明示。

## prompts.py 六處文案

每處把 `{"polished":["第0段",...]}` 形狀說明替換為索引對象形狀，並保留
「段數恰為 $n、禁止增刪合併」語義（措辭改為索引對齊表述）。中文 prompt 字面量，
E501 豁免適用。

## 取捨與兼容

- **Token 開銷**：25 段約多 ~390 ASCII bytes（`{"i":N,"text":…}` 包裹），換取
  結構可檢測性；相對每次批調用的正文體量可忽略。
- **不兼容變更**：舊純數組輸出將被拒（`polished_mismatch`→糾偏重投會要求新格式；
  若模型固執舊格式則 abort）。不做雙協議兼容——兩種合法形狀反而增加漂移面。
- **Rollback**：單 commit，revert 即回到純數組契約；state/ 資料不受影響
  （契約只在運行期）。
