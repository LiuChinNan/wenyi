# PRD：polished 段級旗標 + 譯後獨立潤色遍

## 為什麼做（Why）

實證 bug（`orchestrator.py:4646-4663` vs `:3182-3191`）：translate 開啟
`pipeline.polish` 時，polish 在批內、落盤前執行；一旦拋出（如
`empty_polished_item`、`empty_content`），該批譯文從未寫入 segment，
異常直達章級中止——昂貴的翻譯結果被丟丟棄，續跑整批重翻。

主上裁定新模型：**翻譯與潤色徹底解耦**。段級顯式 `polished` 旗標落在
chapters/<chN>.json；翻譯只產出 `polished=false` 的譯文；潤色是獨立遍，
按配置批次送 LLM、成功即翻旗。任何 polish 失敗都不影響譯文存在。

## 要改什麼（What）

1. **Segment 模型**（data model）：新增段級欄位 `polished: bool | None = None`
   - `None`（舊資料缺欄位）→ 視為已完成潤色的遺留段，polish 遍跳過（向後相容，
     不會把全書舊章重潤）
   - 翻譯寫入 target 時置 `polished=False`
   - 潤色成功後置 `polished=True`
   - `to_dict/from_dict` 自然序列化進 chapters/<chN>.json
2. **解耦翻譯**（`_process_batch`）：刪除批內 `polisher.rewrite()` 呼叫；
   `pipeline.polish` 不再影響翻譯批次流程
3. **章末潤色遍**（`_translate_chapter` 尾部，標點規範化之後）：
   - `pipeline.polish=true` 且章內存在 `polished=False` 段時執行
   - 按 index 序取未潤色段，沿用現有字元預算打包（`_pack_contiguous` 同語義）
     成子批，逐子批呼叫 `Polisher.rewrite`；成功 → 置 `polished=True` 並
     `save_chapter` 增量落盤
   - 子批失敗（PolisherError / EmptyContentError）→ 記事件 `polish_deferred`
     （reason/索引/段數），該子批保持 `False`，**其餘子批繼續**
   - 潤色遍結果不影響章完成狀態（翻譯完成即 DONE）
4. **`run_polish` 命令接上新模型**：
   - 章內存在 `polished=False` 段 → 自動只補跑這些段（成功翻旗）；無 → 全章照舊
   - 新增 CLI 旗標 `--full` 強制全章重潤
   - 快照/原子寫/digest 沿用現有機制

## 批次一致性（主上問答）

潤色子批按「未潤色段列表 × 字元預算」確定性打包：同一配置下首次潤色與
斷點續跑的切分完全可復現（剩餘 false 列表 + 相同預算 → 相同邊界）。
與翻譯批的邊界**不要求相同**——等長契約以每次呼叫為界，跨呼叫無耦合；
為對齊翻譯批而持久化批次分配表屬零收益狀態，不做（YAGNI）。改
`segment.max_chars_per_batch` 會改變切分——屬預期行為。

## 不做什麼（Not）

- 不動 Polisher 內部恢復機制（糾偏/砍半照舊，耗盡才 defer）
- 不動 translator / review / assemble 各階段契約
- 不持久化批次分配表（見上）
- 不為舊資料回填 `polished` 欄位（缺席=已潤色遺留段）

## 驗收標準（Verify）

- `uv run pytest tests/test_orchestrator.py tests/test_run_polish.py -q` 全綠；
  全套 `uv run pytest -q` 無回歸；ruff 任務範圍通過。
- 行為驗收（FakeClient 斷言）：
  - 翻譯完成後每段 `target` 非空且 `polished == False`（chapters JSON 可見）
  - 潤色遍成功 → 對應段 `polished == True` 且增量落盤
  - 某子批拋 PolisherError → 該子批保持 `False`、其他子批完成、章仍 DONE、
    `events.jsonl` 含 `polish_deferred`
  - 重跑 translate：已有 target 段跳過（現有 already_translated 語義不變）
  - 重跑 polish 命令：只處理剩餘 `False` 段；全 `True` 後再跑 → 全章模式（或提示無待潤）
  - 舊格式章檔（無 polished 欄位）載入不報錯、polish 遍跳過
  - `--full` → 忽略旗標全章重潤
