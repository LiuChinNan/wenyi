# Implement — known_context 身份映射蒸餾（含 B 檔四章重跑）

## ordered checklist

1. 改 `_render_accumulated`（`trans_novel/pipeline/understanding.py:934-984`）：
   - bible chars `:947-956`：去 gender（刪 `g` 拼接），跳空條（`source` 與 `target` 皆空 → skip）。
   - bible terms `:957-966`：跳空條（已無 gender）。
   - fallback chars `:976-979`：去 gender + 跳空條；fallback terms `:980-983`：跳空條。
   - 行格式保持 `  - target(source)[别名]`，`()` 零出現。
2. 檢出端零動：`analyzer.py:550-615`、`prompts.py:662-672` 不碰（抽查 diff 確認）。
3. A 檔驗證：`ruff` + `pytest tests/test_chapter_bible_reconcile.py tests/test_analyzer_recovery.py`；
   真實 `analysis.json` 只讀渲染斷言（無 gender 片段、無 `  - ()`、前後行數對比）。
4. B 檔重跑（A 綠後）：ch6/11/14/15 強制重投逐章分析，對比閘後角色/術語數
   （基線 `HANDOFF_0906_1002:25-31`）；digest 15/15 合規複核。
5. `trellis-check`（Agent 形）→ Spec 有新知才 `trellis-update-spec` → Phase 3.4 commit。

## validation commands

```bash
ruff check trans_novel/pipeline/understanding.py
pytest tests/test_chapter_bible_reconcile.py tests/test_analyzer_recovery.py
```

## B 重跑注意（坑，勿重踩）

- 指紋門控擋重跑：須強制重投（狀態重置或窗參數覆寫），否則 0 請求空轉。
- 日誌配對：請求 user 內源文窗前 300 字對章全文子串；222 merge/vote/book 級無章標記請求
  佔響應槽，須佔位對齊（`pend[0][0]==st` 守衛），見 `HANDOFF_0906_1002.md:12-16`。
- 計數以 `normalize_chapter_evidence` 閘後落盤數為準（raw 含垃圾項虛胖）。

## risky files / rollback

- 僅 `trans_novel/pipeline/understanding.py` 一檔；回滾 = 還原該函數。
- 無 schema、無落盤格式、無 prompt 模板變更；不新增測試檔（硬約束）。
