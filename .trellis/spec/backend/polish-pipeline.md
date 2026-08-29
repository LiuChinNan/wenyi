# Polish Pipeline — polished 段級旗標與譯後獨立潤色遍

> 2026-08-25 定型（任務 `08-25-polish-defer-keep-translation`）。翻譯/潤色徹底解耦：
> polish 失敗永不丟譯文。實證起點：批內內聯潤色在落盤前拋出 → 整批譯文蒸發
> （舊 `orchestrator.py` `_process_batch` 缺陷）。

---

## 1. Scope / Trigger

- 觸發：改動 translate→polish 資料流、Segment 序列化欄位、章末後處理順序、
  `run_polish` 命令語義時，必讀本契約。
- 屬跨層契約（data model ↔ orchestrator ↔ CLI ↔ chapters/*.json 持久化）。

## 2. Signatures

```python
# ingest/models.py — Segment 新增欄位
polished: bool | None = None   # None=遺留段(視為已潤色) / False=待潤 / True=已潤

# pipeline/orchestrator.py
def _process_batch(...) -> _BatchResult        # 純翻譯，無 polisher 呼叫
def _run_chapter_polish_pass(ci, store, chapter, text_segs, term_snapshot, style)
def run_polish(input_path, *, chapter, mode="polish", full: bool = False, ...)
```

CLI：`trans-novel polish --chapter N [--full]`。

## 3. Contracts

| 欄位/事件 | 契約 |
|---|---|
| `Segment.polished` | 翻譯寫 target 時置 `False`；潤色成功置 `True`；`to_dict/from_dict` 序列化進 `chapters/<chN>.json` |
| `None` 語義 | 舊資料缺欄位 → 遺留已潤色段，潤色遍跳過（**不回填、不全書重潤**） |
| `pipeline.polish` | 只控制章末潤色遍是否執行；**不再影響翻譯批次流程** |
| 章末順序 | 批次翻譯 → 標點規範化 → **潤色遍** → 同步 `context.recent_targets` 與 `translation_history` → 全章術語抽取 |
| `polish_deferred` 事件 | 子批失敗時寫入 events.jsonl：`reason/chapter/start_index/count`；該子批保持 `False`，其餘子批繼續 |
| `run_polish` 三態 | 章內有 `False` 段 → 只補這些段；無 → 全章現行行為；`--full` → 強制全章 |
| 快照/原子寫 | `run_polish` 沿用 PolishRunStore before/after 快照 + 校驗全過才覆寫 |

## 4. Validation & Error Matrix

| 條件 | 行為 |
|---|---|
| 潤色遍子批拋 `PolisherError`/`EmptyContentError` | 記 `polish_deferred`，該子批保持 `False`，繼續其餘子批；**章仍 DONE** |
| 潤色遍全部成功 | 對應段 `True` + `save_chapter` 增量落盤 |
| 舊格式章檔載入 | 不報錯，`polished=None`，遍跳過 |
| `run_polish` 無 `False` 段且未 `--full` | 全章模式（現行語義） |

## 5. Good/Base/Bad Cases

- **Good**：17 段批潤色失敗 → 譯文已在盤、旗標 `False`，稍後 `polish --chapter N --pending` 補跑。
- **Base**：全新翻譯 → 全部段 `False` → 章末遍一次跑完 → 全 `True`。
- **Bad**（禁止）：在 `_process_batch` 內呼叫 `polisher.rewrite()`——重現丟譯文缺陷。

## 6. Tests Required

- `tests/test_orchestrator.py`：翻譯後段 `target` 非空且 `polished is False`；
  失敗子批 defer + 其餘完成 + 章 DONE + `polish_deferred` 事件存在；
  legacy 無欄位跳過；下一章 prompt 收到的是**潤色後**的前章文本（滾動上下文同步回歸）。
- `tests/test_run_polish.py`：只補 `False` 段（payload 斷言）、成功清旗、
  非 pending 段不變、`--full` 全章、CLI 轉發。

## 7. Wrong vs Correct

### Wrong

```python
# _process_batch 內：polish 在落盤前執行，拋出即丟整批譯文
targets = self.translator.translate_batch(...)
if self.config.pipeline.polish:
    targets = self.polisher.rewrite("polish", targets, ...)   # ← 拋出=譯文蒸發
```

### Correct

```python
# 翻譯只產譯文並標記；潤色是章末獨立遍，逐子批 defer-friendly
for s, t in zip(batch, res.targets):
    s.target = t
    s.polished = False
store.save_chapter(chapter)          # 譯文先落盤
# ...章末：_run_chapter_polish_pass() 逐子批，失敗僅 defer 該子批
```

## Common Mistake: 章末改寫 target 後忘記同步下游快取

**Symptom**：下一章的滾動上下文/術語歷史用的是未潤色文本。
**Fix**：潤色遍之後必須重新同步 `context.recent_targets[-retained:]` 與
`_update_translation_history`（2026-08-25 質檢捕獲，已加回歸測試）。
