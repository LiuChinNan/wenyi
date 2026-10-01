# 術語審查狀態機執行計畫（終稿，待 start）

## 邊界與依賴

按 `prd.md` 分步交付保存／裁決／確認；只動 glossary Web 審查必要契約、未決投影與 UI；不做逐筆裁決與 P1 提取改寫。依賴：`prd.md`＋`design.md` 終稿已定；`implement.jsonl`／`check.jsonl` 已配置。

## 順序

1. 唯讀盤點存量 `keep=1 + open>0` 分佈，決定正規化為待裁決；若分佈超出預期，停下回報不硬上。
2. 後端回歸先行（RED）：擴充 `tests/test_speech_web.py`、`tests/test_glossary_review_loop.py`——refine 異譯新增未決且舊 keep 清零、研究／同譯不清；fix 不動 keep 與未決；resolve 只關衝突不設 keep；確認要求未決 = 0 且 revision 有效；`retire_unreviewed` 跳過待裁決。
3. 後端最小實作（GREEN）：拆 fix／refine／resolve 的 keep 副作用；列表提供未決數；確認／取消確認端點加未決＋退役＋revision 守衛；檢查 CLI `glossary-keep` 與退役流程，有實際工作流證據才跟改。
4. A2UI 先行：更新 `.trellis/spec/frontend/term-review.a2ui.json`（`TermSelectionActions` 進 `TermToolPanel.contains`），再改 `TermToolPanel`／`TermReviewWorkbench`／`TermActionPanel`；NLP／研議留詳情區。
5. 前端測試擴充既有 `GlossaryGrid.test.tsx`：未決僅裁決、裁決後僅確認、`ok+open>0` 不准確認、研議衝突提示、409 保草稿、成功後選中／焦點；不新增 prompt 專測檔。
6. 全範圍 `trellis-check`（frontend＋backend），確認 spec 是否需同步；commit 訊息擬入 `./git_commit_msg`，未批准不 commit。

## 驗證（預期全 0 exit）

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m pytest -q -p no:cacheprovider tests/test_speech_web.py tests/test_glossary_review_loop.py
uv run ruff check .
uv run pytest
pnpm --dir frontend typecheck
pnpm --dir frontend test -- --run
pnpm --dir frontend build
```

DOM 抽查＋768×1024、1024×768、834×1194；環境不足明確列未驗。工作樹有多個髒檔，動工前與交付時逐項核對，不碰他人作業。
