# Design: prompt 契約 P0

## 邊界

改 `agents/prompts.py`（條款措辭、常數）、`agents/editor_notes.py`（female/director 條款）、
`agents/analyzer.py`、`agents/synopsis.py`、`pipeline/editor_notes_run.py`、
`pipeline/understanding.py`；新增 `agents/digest_state.py`（純函式 normalize_state）。
不動 validate 三閘、不動渲染端、不動 preset 集合。

## 契約

```python
# agents/digest_state.py
def normalize_state(raw: Any) -> tuple[dict[str, str], list[str]]:
    """dict / list[{character,state}] / str → (角色→狀態, 超長角色名)。
    不截斷（llm-output-preservation）：超長只回報，由呼叫端發事件。"""
```

- `analyzer` 與 `synopsis` 都用它（同源）；analyzer 移除 `[:400]`，改回報 over_cap。
- `synopsis.digest_chapter`：`max_tokens = DIGEST_MAX_CHARS + DIGEST_STATE_MAX_CHARS * 4`。
- `understanding`：`digest_state_over_cap` 事件（章、角色名、長度）。
- 常數接線：`editor_notes_run` 用 `NOTE_CONTEXT_WINDOW`；`analyzer`/`understanding` 用
  `DIGEST_SOURCE_WINDOW`。

## 條款措辭（互斥消解）

1. director：「四、下一拍**操作建議**（保持/加重/換角度…）——是建議不是事件預測；
   不預測之後會發生什麼」。
2. GENERATE 規則 7 例外加：「指令類（第二人稱實戰指令、下一拍操作建議）與女角沉浸自述照辦」。
3. female 反差弧：「四、痴女化的落點——**心裡**先跨過去（想要更多、語氣變軟變黏）；
   現實動作與台詞仍受三態上限」。
4. 意淫④ 移到三態之後成獨立條「**兩段力度曲線（現實）**」，並與三態①相容說明
   （未插入＝啟動期＝溫柔）。
5. 優先序句：「想像層（開關自開、超前伏筆、被強迫幻想）不受場面事實與三態約束；
   **現實層**一律以原文場面事實與三態為準；進度貼合針對現實互動，不限制想像」。

## 取捨

| 取捨 | 選擇 | 理由 |
|---|---|---|
| 超長 state 截斷 vs 保留 | 保留＋事件 | `llm-output-preservation`：描述性欄位不得因長度丟棄；400 是 prompt 意圖，不是准出閘 |
| 備援 max_tokens 固定 vs 依角色數 | 依常數預算（400+400×4） | 單角色預算封頂會讓多角色 JSON 截斷 → 全失；4 角色涵蓋本書實測（2–3） |
| normalize 放哪 | 新 `digest_state.py` | 兩個 agent 都要用；放任一方會讓另一方反向依賴 |

## 回滾

純措辭與純函式；回滾＝revert。無持久化 schema 變更。

## 風險

- 移除截斷後 state 可能變長（實測 max 207，風險低）；事件可觀測。
- 措辭改動可能改變模型行為（需 ch12 一跑確認互斥消失）。
