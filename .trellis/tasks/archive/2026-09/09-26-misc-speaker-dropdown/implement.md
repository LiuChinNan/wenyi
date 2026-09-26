# Implement — MISC speaker

## Checklist

1. 後端 `speech_web.py`：加 `MISC_SPEAKER = "MISC"`；`_roster_sources` 併入；`_resolve_canonical` 首行放行；補 `pytest`（assign MISC 成功、confirm MISC 成功、空 roster 下 MISC 仍可 assign、revision/stale 不變）。
2. 前端 `types.ts`（可選）：導出 `MISC_SPEAKER` + `MISC_LABEL`；若加則兩處 dropdown 共用。
3. `SpeakerCombobox.tsx`：options 尾加虛擬項；`speakerDisplayLabel` 處理 MISC；空 roster 也顯示 MISC；現有 1-9/搜尋/預覽邏輯不動。
4. `FilterBar.tsx`：speakerOptions 尾加 MISC。
5. 前端測試：既有 `App.test.tsx` 補 MISC 出現/指派/過濾斷言（deterministic 邏輯允許測試；不新增 prompt 測試）。
6. 驗收：`tsc --noEmit`、`vitest run`、`uv run ruff check` 相關檔、`uv run pytest` 相關檔（speech batch）。

## Validation

- `pnpm --dir frontend typecheck` 或 `npx tsc --noEmit`
- `pnpm --dir frontend vitest run`（或 repo 約定命令）
- `uv run ruff check trans_novel/speech_web.py`
- `uv run pytest tests/test_speech_fix_cli.py -q`（及 batch 相關測試）

## Rollback

- 任一驗收紅：revert 本 task diff，重跑驗收；不動 roster/存量章節。
