# design：understand 三步參數化＋X-NER 雙軌

## 架構與邊界

- 只動三層：`cli.py`（參數面）、`orchestrator.py`（透傳）、`pipeline/understanding.py`（分支）＋ `agents/dialog_attribution.py`（payload 切 `eff` 一處）。
- 不動：prompt 模板文字、provider、重試契約、glossary SSOT、state 檔形狀、事件既有命名（只新增三個 `*_skipped`）。
- `translate`／`prepare` 路徑：`options=None` → `build()` 內三旗預設全開 → 與現行逐位元一致。

## CLI 契約（repo-native，`translate` 式）

```python
def understand(
    input: str,
    chapters: str | None = typer.Option(None, "--chapters", ...),  # 不變
    extract: bool | None = typer.Option(None, "--extract/--no-extract", help="..."),
    dialog: bool | None = typer.Option(None, "--dialog/--no-dialog", help="..."),
    reduce: bool | None = typer.Option(None, "--reduce/--no-reduce", help="..."),
)
```

- `None`＝預設開；顯式 `--no-*` 關。全關 → usage error exit 2（對齊 `nlp fix` 互斥守衛風格）。
- `--chapters` 解析不變（含非法 int 的既有 `ValueError` 路徑）。
- `_understand_impl` 把三旗（`None→True`）交給 `Orchestrator.run_understanding(..., extract=, dialog=, reduce=)`；結尾總結按實際跑的步驟印（現行只印章數＋概覽有無，擴為三步狀態行，不動既有行格式，只追加）。

## Orchestrator／Options 契約

- `run_understanding(input_path, chapters=None, progress=None, extract=True, dialog=True, reduce=True)`；`@_record_run_metrics` 不動。
- `UnderstandingRunOptions` 新增 `run_extract/run_dialog/run_reduce`（預設 True）。`ensure_understanding` 透傳（`options is None` 維持 2 參數縫，避免破注入 lambda）。
- `prepare`＋`activate` 永遠跑（新數據＝重 ingest 入口）。

## `build()` 分支（順序不變，只加門）

```
build(store, progress, options):
  loaded = load chapters
  if run_extract: _map_chapter_evidence(...)   # 不變（含 wave 末增量歸併）
  else: log extract_skipped
  if run_dialog: _prefill_dialog(...)           # payload 切 eff（下節）
  else: log dialog_skipped
  _migrate_staging_if_needed(...)               # 僅 reduce 開時跑（reduce 前置）
  if run_reduce:
    _finalize_bible(...)   # canonical+bible+style+notes
    seed_glossary(final) + _sync_glossary_aliases
    synopsis 合成        # 不變
  else: log reduce_skipped
```

- `extract` 關但 `reduce` 開：`loaded` 照常從 store 讀，`reduce` 吃既有證據（digest 門控自然 0 LLM）。
- 全開時事件序、落盤序與現行一致（`concurrency=1 byte-identical` 不破）。

## X-NER 雙軌聲明

| 用途 | 軌 | 說明 |
|---|---|---|
| LLM 輸入（extract 統掃、`digest_chapter` 回退、`dialog` payload、style 取樣） | `eff` | 無標註回退原文（`eff` property 語義） |
| `normalize_chapter_evidence` 字面命中校驗 | 原文 | 防 `<X-NER>` 標籤破壞 source 命中（捏造閘誤殺）；`analyze_chapter_once` 內部：prompt 用 `eff`、校驗用原文（需拆參或雙傳，見實作） |
| 指紋 `action_fingerprint.input_text` | `eff` 窗口 | `apply-nlp` 改標註 → 指紋變 → 自動重投（無 `--force` 即重入） |
| 候選門控 `_is_candidate` | 原文 | 標點判定不受標籤干擾 |
| `_is_meta_chapter`／purge 語料／fallback 舊預掃 | 原文 | 結構判定，不屬理解語義，不動 |

- prompt 模板零改動（只換 `source=` 字串）；`INLINE_ANNOTATION_RULE` 照常恆掛。
- `_fingerprint_messages` 既有 `<X-NER` 條件分支保留（`eff` 有標籤即走標註版指紋）。

## 相容與回滾

- 預設呼叫（無開關）三旗全 True → 行為、事件、產物與現行一致；既有測試（`test_cli::test_understand_command_runs_full_build_with_chapter_filter` 等）應零改通過。
- 回滾＝revert 本任務 commit；state 檔無形狀變更，無遷移。
