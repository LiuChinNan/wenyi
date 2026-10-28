# 設計：editor notes 硬化

## 1. 替換語義（P0）

### 現況

```python
# editor_notes_run.py（現行）
for batch in _pack_batches(targets, budget):
    found = agent.detect(batch, enabled_kinds)
    refreshed |= {batch[pos].index for pos in found}       # 候選 → 稍後無條件刪舊
    for preset in presets:
        produced = agent.generate_batch(picked, preset)    # 失敗回 {}（與「空結果」同形）
        for pos, notes in produced.items():
            generated[picked[pos].index].extend(notes)
_apply_notes(chapter, generated, enabled_kinds, refreshed)
```

`_apply_notes`：`seg.index in refreshed and kind in enabled_kinds` → 刪舊。

### 新契約

替換條件改為 **(段, kind) 級成功集合**：

```python
succeeded: dict[int, set[str]] = {}   # Segment.index → 本輪生成成功的 kind 集合
...
result = agent.generate_batch(picked, preset)      # 回 GenerationBatch
if result.ok:
    for seg in picked:
        succeeded.setdefault(seg.index, set()).add(preset.kind)
    for pos, notes in result.notes_by_position.items():
        generated.setdefault(picked[pos].index, []).extend(notes)
...
_apply_notes(chapter, generated, enabled_kinds, succeeded)
```

`_apply_notes` 刪舊條件：`kind in succeeded.get(seg.index, ())`。

### 失敗判定（`generate_batch` 內）

`ok=False` 的情形：

| 情形 | 現行 | 新判定 |
|---|---|---|
| LLM 例外 / 連線失敗 | `_ask_json` 回 `{}` | `_ask_json(default=None)` → `None` → `ok=False` |
| 回應非 dict/list（含 JSON 截斷修補失敗） | `notes_raw` 非 list → 事件 + `{}` | `ok=False` |
| `data["notes"]` 缺失或非 list | 事件 + `{}` | `ok=False` |
| 空 list `{"notes": []}` | 合法空結果 | `ok=True`（候選段舊註記移除，語意不變） |

實作：`_ask_json(..., default=None)`；新增 frozen dataclass

```python
@dataclass(frozen=True)
class GenerationBatch:
    notes_by_position: dict[int, list[EditorNote]]
    ok: bool
```

`detect` 不動（偵測失敗＝候選集空＝不動任何段，已是安全的）。

### 為何不用「例外向上拋」

Agent 契約（`agents/base.py`）：單一 LLM 失敗不得中斷管線。改成拋錯會讓 `run_editor_notes`
整體失敗於第一章，與既有 review/analyzer 的降級語義不一致。

## 2. 回報（P1）

- `run_steps`：`notes_summary = self._editor_notes.run_if_enabled(...)` 結果寫入
  `result["editor_notes"]`；總閘關閉 → `None`（與 `report=None` 同形，呼叫端可判）。
- `_finish_steps_locked` 新增同名鍵（為掉出 dict 的舊路徑保底）。
- `run_review`（`steps=={"review"}` 快路徑）同樣回傳 `editor_notes`。
- CLI `translate`：`_translate_impl_or_raise` 收到 `result["editor_notes"]`，enabled 時印
  `編者註記：N 條（K 章，替換 M 條）` 一行；`enabled=False`/`None` 不印（不製造噪音）。

## 3. 章級併發（P2）

### 形狀

`run_editor_notes` 抽兩層：

```
_collect_chapter(agent, chapter, presets, enabled_kinds, budget)
    → (candidates: int, generated: dict[int, list[EditorNote]], succeeded: dict[int, set[str]])

run_editor_notes:
  if concurrency == 1: 逐章  collect → _apply_notes → save（現行路徑，事件序不動）
  else:                wave 切章 → 線程池 collect（只讀章 + LLM，不寫 state）
                       → 主線程依 manifest 章序 _apply_notes + save_chapter
                       → 主線程發 editor_notes_chapter_done 事件（依章序）
```

### 契約（照 `chapter-bible-reconcile §10`）

- **只讀不寫**：worker 內 `store.load_chapter` 只讀；所有 `save_chapter` 與
  `editor_notes_*` 事件留主線程，避免事件序競態。
- **確定性**：`editor_notes_concurrency=1` 與現行逐位元組相同；`>1` 時產物與 =1 相同（章內
  決定性），只有 `events.jsonl` 的時間戳/交錯可能不同 → 測試只比 state，不比 events 全序。
- **失敗**：worker 例外（章檔壞）→ 記 `chapters_failed`，不中斷其他章。
- **成本**：LLM client 已是 review 併發既有用法（`review_workflow.py:423`），無新增同步需求。
- **用量**：`runtime` 的 usage 累加沿用 review 模式（worker 內累加，結束後主線程 flush）。

### 為何不是「進程級並行」

`store.lock()`（`.run.lock`）是書級獨佔，與 translate/review 同鎖是刻意設計（避免
last-writer-wins 丟段）。本次只做章級（同一鎖內）。跨命令並行屬另一決策，不在本任務。

## 4. 一級 step（P3）

> **2026-10-29 主上修正**：notes 不依賴 review。註記只需要定稿譯文（translate＋polish），
> 把 notes 掛在 review 尾巴是錯的耦合——39 章書的 review 要 ~30 分鐘，註記白等。
> 故執行位置改到 **translate 之後、review 之前**，並移除 `run_review` 內 hook。

- `ALL_STEPS = ("translate", "notes", "review", "report", "assemble")`。
- `_finish_steps_locked`：在 `glossary_scope` **之前**執行
  `if "notes" in steps: notes_summary = self._editor_notes.run_if_enabled(...)`
  （取代原 `{"review","assemble"} & steps` 隱式觸發＋review 後位置）。
- `run_review`：**刪除** hook（`steps=={"review"}` 快路徑不再順帶跑註記）。
- `run_all`：`if self.config.language.editor_notes: steps.add("notes")`。
- CLI `translate`：`--notes/--no-notes` → `config.language.editor_notes = notes`；
  加進 `--chapter` 的 `ignored` 清單（與 `--review` 等一致）。

### 步驟序契約

`run_steps` 內固定順序：translate → **notes** → review → qa → report → assemble。
notes 只讀 `target`（定稿譯文），不讀 review 產物；review 之後改動 target 的路徑只有
`review-apply`（獨立指令，非本流程），故順序安全。

## 5. 風險與回退

| 風險 | 緩解 |
|---|---|
| `generate_batch` 回傳型別改動波及既有測試／呼叫端 | 只有 `editor_notes_run.py` 與 `tests/test_editor_notes_agent.py` 使用；一次改完 |
| 併發下 FakeClient／replay cache 非線程安全 | 測試用 concurrency=2 打同一 fake 書，與 =1 產物逐章比對；實書 dry-run 不強制 |
| `notes` step 進 `ALL_STEPS` 破壞既有 `run_steps` 呼叫 | 舊呼叫不帶 `notes` → 不跑（明確優於現行隱式觸發）；`run_all` 仍自動加 |
| 回退 | 四階段各自獨立 commit-able；P2 以 config 預設 1 隔離風險 |

## 6. 驗證策略

- 單元：`tests/test_editor_notes_run.py` 加 3 案（生成失敗保留／成功回空仍移除／部分 kind 成功）；
  `tests/test_editor_notes_agent.py` 改回傳型別斷言；`tests/test_editor_notes_config.py` 加併發邊界；
  `tests/test_orchestrator_contract.py` 加 notes step 與摘要鍵。
- 整合：concurrency=1 vs 2 同書 state 逐章相等。
- 全量：`uv run pytest -q --ignore=tests/test_docx.py --ignore=tests/test_cli.py --ignore=tests/test_glimmer_zhtw_smoke.py`。
