# Implement: 章節摘要 prompt 收斂——單一 digest 契約

驗證指令一律 `cd /Users/cnliu/project_cn/github.work.wenyi`。

## 步驟（依序，每步跑完再下一步）

1. **常數＋規格片段**（`trans_novel/agents/prompts.py`）
   - 新增 module 級 `DIGEST_MAX_CHARS = 400`、`_DIGEST_SPEC`（見 design 契約段）、
     `DIGEST_SOURCE_WINDOW = 8000`、`NOTE_CONTEXT_WINDOW = 12000`。
   - `_UNIFIED_DIGEST_FIELD` 改吃 `DIGEST_MAX_CHARS` ＋ `_DIGEST_SPEC`；刪「首欄」；條件句合併。
   - `CHAPTER_DIGEST_SYSTEM` 改由 persona ＋ 同規格片段組成；刪「不超過 200 字」。
   - 驗證：`uv run python -c "from trans_novel.agents import prompts as p; print(p.DIGEST_MAX_CHARS, '400' in p.CHAPTER_DIGEST_SYSTEM.template, '200' in p.CHAPTER_DIGEST_SYSTEM.template)"`
     → 期望 `400 True False`。

2. **B 產出吃常數**（`trans_novel/agents/synopsis.py`）
   - `digest_chapter`：`source[:DIGEST_SOURCE_WINDOW]`、回傳 `[:DIGEST_MAX_CHARS]`、
     `max_tokens=max(600, DIGEST_MAX_CHARS * 2)`。
   - 驗證：`uv run pytest tests/ -q -k "synopsis or digest" | tail -1` 全綠。

3. **A 截斷吃常數**（`trans_novel/agents/analyzer.py`）
   - 兩處 `[:400]` → `[: prompts.DIGEST_MAX_CHARS]`；docstring 的「≤400」改引用常數語義。
   - 驗證：`uv run pytest tests/ -q -k "analyzer" | tail -1` 全綠。

4. **雜湊改名**（`trans_novel/pipeline/runstore.py` ＋呼叫點）
   - `source_chapter_digest` → `source_content_hash`（grep 全庫 `source_chapter_digest` 確認 0 殘留）。
   - 驗證：`grep -rn "source_chapter_digest" trans_novel tests | wc -l` → `0`；
     `uv run pytest tests/ -q -k "runstore or cache or resume" | tail -1` 全綠。

5. **fallback 標記**（`trans_novel/pipeline/understanding.py`）
   - 三站點（digest_only／options 狀態機／預設路徑）決定 `digest_source`；`_run` 回傳三元組；
     wave 末寫 `loaded[ci].meta["source_digest_source"]`。
   - 驗證：`uv run pytest tests/ -q -k "understanding or preparation or analyzer_recovery" | tail -1` 全綠。

6. **窗常數落地**（`trans_novel/pipeline/editor_notes_run.py:275`）
   - `[:12000]` → `[:prompts.NOTE_CONTEXT_WINDOW]`（或既有 import 路徑）。
   - 驗證：`uv run pytest tests/test_editor_notes_run.py -q | tail -1` 全綠。

7. **新增確定性測試**（既有測試檔內擴組，不開新 prompt 測試檔）
   - `tests/test_synopsis*.py`（若無則用既有 synopsis 測試檔）：B rendered system 含
     `DIGEST_SPEC` 關鍵子串（「關係進度」「衣著」「隨身道具」）且不含「200 字」；
     `digest_chapter` 回傳截斷受 `DIGEST_MAX_CHARS` 控制（monkeypatch 常數為小值驗證）。
   - understanding：fallback 觸發時 meta 寫 `"fallback"`、主路徑寫 `"analyzer"`。
   - 驗證：上述新測試單跑綠。

8. **實測（低成本，1 次 LLM）**：對 ch12 源文跑 `synopsizer.digest_chapter`（fast tier，
   ~1k tok），記錄輸出長度與是否含衣著/進度欄（如實記錄，不作為硬性通過條件）。
   - 命令：`export STRATA_API_KEY=...`；`uv run python - <<'PY'`（載入 ch12 源文拼接 → 呼叫
     → 印長度與欄位命中）。

9. **全量＋lint**：`uv run pytest -q | tail -2`、`uv run ruff check trans_novel tests | tail -1`。

10. **spec 同步**：`prompts-conventions.md` §28 進度感知注入段補「單一 digest 契約
    （`DIGEST_MAX_CHARS`＋`_DIGEST_SPEC`，A/B 同源）、fallback 標記
    `source_digest_source`、雜湊改名 `source_content_hash`」；`index.md` 掛行。

11. **commit 草稿**寫入 `./git_commit_msg`（行為／機械分節），等主上批准後才 commit。

## 驗收對照（PRD Acceptance）

| PRD | 對應步驟 |
|---|---|
| 1 全量綠 | 9 |
| 2 確定性測試 | 1、2、3、4、5、7 |
| 3 實測 digest_chapter | 8 |
| 4 spec 同步 | 10 |

## 回滾點

步驟 1–3（prompt/常數）與 4–6（pipeline）可分別回滾；每步跑完即驗，不累積未驗改動。
