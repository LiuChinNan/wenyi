# Implement — Standalone polish workflow command

## 執行順序（每步可獨立驗證）

### Step 1: `Polisher` 三 mode（`agents/polisher.py` + `agents/prompts.py`）
- `expand` / `drill` 兩新方法，**等長契約**（複用 `polish()` 校驗）；差異只在 prompt 指令。
- 新 prompt 模板：`expand_system/expand_user`、`drill_system/drill_user`（或單模板帶 mode）；指示 expand 段內 `\n` 分段、drill 不刪段。
- LLM/結構錯誤 → `PolisherError(ValueError)` + snake_case code（`protocol_error` 系）。

**驗證**：
```bash
uv run pytest tests/ -k polisher -x
# 新增單測：expand 等長 + \n 分段、drill 等長、錯誤上拋
```

### Step 2: `PolishRunStore`（`pipeline/polish_run.py`）
- 目錄 `polishes/polish-<ts>/`：`before/after/result.json/events.jsonl/usage.json`。
- **先試 StageRun 抽取**：`runstore.py` 加輕量共用基底（目錄命名、原子 JSON、events、usage、result status 骨架），`PolishRunStore` 用。
- **stop rule**：若抽取讓 review 測試/產物格式變動 → 退回獨立 `PolishRunStore`（複用 `_write_json` / event 模式），review 一行不動。

**驗證**：`uv run pytest tests/ -k "review or polish" -x`（review 測試必須全綠 = 抽取安全）。

### Step 3: `Orchestrator.run_polish`（`pipeline/orchestrator.py`）
- 流程依 design §3.2：load_chapter → status gate → before 快照 → mode 選 agent → 等長校驗 → save_chapter → after + digest。
- digest：新 helper `_chapter_content_digest(chapter)`（複製 `_review_content_digest` 單章邏輯；全書版已有）。
- 錯誤 → run failed + `result.json` error + **正文未寫**。
- `PolishOutcome` dataclass（run_dir/result/usage，鏡像 `ReviewOutcome`）。

**驗證**：測試書 run_polish(chapter, mode=polish/expand/drill) → chapters/chN.json target 更新、polishes/ 有 before/after/digest。

### Step 4: CLI `polish` 命令（`cli.py`）
- 鏡像 review 骨架；`--chapter` 必填、`--mode` 預設 polish。
- 摘要：mode、段數、before/after digest、run 路徑。

**驗證**：
```bash
uv run trans_novel polish <book> --chapter 3
uv run trans_novel polish <book> --chapter 3 --mode expand
uv run trans_novel polish <book> --chapter 3 --mode drill
```

### Step 5: `review --chapter N`（`cli.py` + `orchestrator.run_review` + `review_run.py`）
- `review` 加 `--chapter N`；`run_review` 加 `chapter: int | None`。
- 工作項限該章段（`_pack_contiguous` 只餵章 N 段）；`BookEvidenceIndex` 建構不變（全書）。
- `ReviewRunStore.start/finish` 加 `subject_content_digest` / `context_content_digest` 欄位（新增，不改舊欄位；`_review_content_digest` 全書值填 context）。
- `RunStore` 加 `chapter_digest(ci)` helper；CLI review 執行前印 stale 提示（舊 review subject digest ≠ 現章 digest）。

**驗證**：
```bash
uv run trans_novel review <book> --chapter 3   # 只報該章 issue；record 含雙 digest
uv run pytest tests/ -k review -x              # 既有 review 測試不破
```

### Step 6: 移除 inline polish（硬刪）
- `config.py`：刪 `pipeline.polish` 欄位+預設。
- `cli.py`：刪 `--polish/--no-polish` flag、`config.pipeline.polish = polish`（:294）。
- `orchestrator.py`：刪 inline 分支（:2834-2837）、`"polish": ...`（:567）、`polished=...`（:1444）。
- `Polisher` 成員保留（run_polish 用）。

**驗證**：
```bash
uv run trans_novel translate <book> --chapter 3   # 不再潤色（對照無變化）
uv run trans_novel translate --help               # 無 --polish
```

### Step 7: 文件
- `docs/pipeline.md` 管線圖（加 polish 循環）、`docs/usage.md` CLI 範例、`README.md`、`docs/zh/configuration.md`（移除 `pipeline.polish` 說明）。

## 驗證命令總覽

```bash
uv run pytest tests/ -q                     # 全測試
uv run python -m trans_novel.cli --help     # CLI 完整
# 手動：在測試書上跑 translate → review → [polish --chapter N → review --chapter N] → review → qa
# 手動：EPUB assemble smoke（expand 產生 \n → 輸出 <br>）
```

## 風險 / 回滾

| 風險 | 緩解 |
|---|---|
| StageRun 抽取破壞 review | stop rule（Step 2）：退回獨立 PolishRunStore，review 零改動 |
| expand `\n` 影響 assemble | 既有 `<br>` 機制已驗證（writer.py:480-487）；smoke test |
| LLM 失敗靜默成功 | 等長校驗 + PolisherError 上拋；run failed 不寫正文 |
| 章 status gate 漏 | run_polish 前置檢查 chapter.status == done |
| 舊 review 讀取相容 | 欄位只新增不刪改；`load_latest_review_result` 不變 |

## 完成條件

- [ ] 7 步全綠
- [ ] 手動驗證目標管線在測試書跑通（含 expand `\n` → assemble `<br>`）
- [ ] 既有 review 測試全綠、產物格式未變
- [ ] 文件更新完畢