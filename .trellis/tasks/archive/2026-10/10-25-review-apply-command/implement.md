# implement.md — review-apply 命令執行計劃

## 執行順序（單 lane，一次一 agent；每步可驗證）

1. **runstore 摘要搬移**
   - `review_workflow.py:90 _review_content_digest` → `runstore.py` 公開
     `review_content_digest(chapters)`（原樣，含 docstring）；`review_workflow.py`
     改 import，內部引用點（:901/:902 及 digest 構造處）改新名。
   - 驗證：`uv run pytest tests/ -k review -x` 全綠（不許出現新 diff）。
2. **`parse_selection` 擴充（nlp/grep.py:233）**
   - 語法 `-N` / `-N-M` 剔除；回傳 4-tuple `(selected, accept_all, reject_all, excluded)`；
     兩呼叫端（cli.py:2462、cli.py:2752）改解包。nlp fix / speech fix 的
     excluded 呼叫端本步僅 `_excluded` 接收（未來語法才用）或即時折算（擇一，
     實作時以最少 diff 為準）。
   - 新增決定性測試：`1,2 3-5`、`-11`（空選）、`1-31 -11`、`a -5`、`r`、回車全拒。
3. **`ApplyRunStore` + `ReviewApplyService`（新檔 review_apply.py）**
   - 按 design.md §2/§4。無 LLM 依賴；建構經 `PipelineRuntime` 注入（只用 config 與
     client 的 usage_summary 可省——不用 client）。
4. **CLI `review_apply` 命令**
   - 參數：`--review-id`、`--chapter`、`--all`；交互選號流程仿 nlp fix
     （console.print + stdin readline）。
5. **review-apply 端到端測試**（fake state fixture，仿 polish 測試套路）
   - AC1 幂等重放（同 review 二次套用消耗新 fresh review 或以 skip_idempotent 計數驗證 R4）
   - AC2 digest 新鮮度拒絕（手動改一段 target → Exit 1、零寫）
   - AC5 其餘段 byte 不變（全章文件 diff 只含 target）
   - interactive：stdin monkeypatch 輸入 `1 -2` / `a` / `r` 三例。
6. **真書演練（verification-before-completion）**
   - 對實書 state 跑 dry選號一次不寫盤 → 改前備份 state（rsync 時戳目錄）→ `--all`
     寫入 → `assemble` 重渲 → 人工抽查 3 段（含 ch4 引號段）。
   - 觀測命令 + 預期輸出：
     - `python3 -c "…比較 applied[] 與 chapters target"` → 筆數一致
     - `uv run trans-novel review <input> --chapter 2` → 舊 issue 不再重報
       （ch2 seg12 休息室），exit 0
7. **trellis-check** → 全量 `uv run pytest`、`uv run ruff check` → Phase 3。

## 驗收命令（AC 對照見 prd.md）

```bash
uv run pytest tests/test_review_apply.py -x          # 新
uv run pytest tests/ -k "grep_selection or parse_selection" -x
uv run pytest                                        # 全量
uv run ruff check trans_novel/
```

## 風險檔案 / 回滾點

- `chapters/ch<N>.json`：寫入前 existing before 快照；state 目錄 gitignored，
  演練前 rsync 全量備份為 state.<ts>.bak。
- `nlp/grep.py`：簽名變更碰兩既有命令 → 該步獨立 commit 顆粒（_commit 由主上
  3.4 一次性批准，備好 commit message 草稿即可）。

## start 前檢查

- [ ] implement.jsonl / check.jsonl 已求生條目（本任務為內聯 dispatch 平台，
      依 workflow 允許 jsonl 閘免檢；still，先求生條目供 2.2 使用）
- [ ] 主上對最終 planning summary 明確批准（approve → task.py start）
