# implement：understand 三步參數化＋X-NER 雙軌

## Checklist（順序執行，串行單 agent）

- [ ] 1. CLI：`understand` 加 `--extract/--no-extract --dialog/--no-dialog --reduce/--no-reduce`（`bool|None`，中文 help）；全關 exit 2；`_understand_impl` 透傳三旗；結尾追加三步狀態行。
- [ ] 2. Orchestrator：`run_understanding` 加三參（預設 True）；`UnderstandingRunOptions` 加 `run_extract/run_dialog/run_reduce`；`ensure_understanding` 透傳（`None` 維持 2 參數縫）。
- [ ] 3. `build()` 分支＋skip 事件（`extract_skipped/dialog_skipped/reduce_skipped`）；migrate 併入 reduce 前；全開路徑零邏輯改。
- [ ] 4. dialog payload 切 `eff`：候選門控仍用原文，`_ask_attributions` 送 `eff`；無標註回退原文（`eff` 語義自帶）。
- [ ] 5. extract 雙軌：prompt 用 `eff`、校驗用原文（`analyze_chapter_once` 內部拆軌或雙傳；指紋輸入＝`eff` 窗口，加註解）。
- [ ] 6. 驗證：ruff＋pytest＋CLI 矩陣（下節）；`analysis.json` 冪等抽查。

## Validation

```bash
uv run ruff check .
uv run pytest tests/test_cli.py -k understand
uv run pytest tests/test_evidence_merge.py tests/test_dialog_prefill.py tests/test_canonical_vote.py tests/test_style_vote.py
uv run trans-novel understand --help
```

CLI 矩陣（fake/小書，有 state 目錄者）：

```bash
uv run trans-novel understand <book>                          # 全開＝現行
uv run trans-novel understand <book> --no-dialog --no-reduce  # 只 extract
uv run trans-novel understand <book> --no-extract --no-reduce # 只 dialog
uv run trans-novel understand <book> --no-extract --no-dialog # 只 reduce
uv run trans-novel understand <book> --no-extract --no-dialog --no-reduce  # exit 2
uv run trans-novel understand <book> --chapters 2,3 --no-reduce             # 範圍＋單步
```

## Review gates

- `trellis-check`：spec（`design.md` 雙軌表）＋`prd.md` 驗收＋ruff＋既有測試。
- 中文 docstring；line-length 100；不新增 prompt 專門單元測試。

## Rollback points

- 每步完成可獨立 revert：CLI／Orchestrator／build 分支／dialog／extract 雙軌。
- 全 revert 回現行 `understand`（state 無形狀變更，無遷移腳本）。
