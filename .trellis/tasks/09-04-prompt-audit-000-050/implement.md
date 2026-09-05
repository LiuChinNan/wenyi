# Implement: 逐 type 單發 audit (translator → reviewer → polisher)

## 順序 (用戶要求一次一 lane, 不並行)

- [ ] L1 translator audit → `research/translator-block-map.md` + block diff 草案
- [ ] L2 reviewer audit → `research/reviewer-block-map.md` + block diff 草案 (依賴: L1 共享塊結論複用, 不重審 persona)
- [ ] L3 polisher audit → `research/polisher-block-map.md` + block diff 草案
- [ ] L4 合成: 三份 map 合併為 `research/prompt-trim-patch.md` (block before/after diff)
- [ ] L5 check: `trellis-check` 核對 C1/C2 紅線 + lint/typecheck

## 每 lane 固定指令 (dispatch prompt 模板)

```
Active task: .trellis/tasks/09-04-prompt-audit-000-050
你是 trellis-research (只找信息, 不改碼, 不給精簡建議)。
讀 trans_novel/agents/prompts.py <行範圍> + merged/000~050 內該 stage 樣本 3-5 個 (手讀, 不 bulk parse)。
輸出 .trellis/tasks/09-04-prompt-audit-000-050/research/<stage>-block-map.md:
block 清單 (眼掃級) | 跨調用零 variance 塊 | 單次調用疑似 dummy schema 字段 (掛 code 消費點 grep) | 對齊/等長契約塊 (標不可動)。
```

## Validation

- `python3 -m py_compile trans_novel/agents/prompts.py`
- `uv run ruff check trans_novel/agents/prompts.py` (若 ruff 可用)
- `uv run pytest tests/ -x -q -k "prompt or glossary or pipeline"` (按實際 test 名調整; 全綠才進 L5)
- 每 lane 結束檢查 research 文件存在 + 錨點完整 (file:line)。

## Rollback 點

- L1/L2/L3 純 research, 無代碼變更, 零回滾。
- L4 patch 未經 `task.py start` 不得進代碼; L5 之前 `git status --porcelain` 確認乾淨。
