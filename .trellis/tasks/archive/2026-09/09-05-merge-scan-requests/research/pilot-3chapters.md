# 統掃合併離線試點對照表（3 章）

## 結論：PASS

## 對照表

| 章 | 模式 | 請求數 | in字數 | out字數 | JSON解析 | digest非空 | digest長度 | 角色數 | 術語數 | 風格鍵齊全 |
|---|---|---|---|---|---|---|---|---|---|---|
| ch3 | 統掃 | 1 | 18801 | 7266 | ✓ | ✓ | 161 | 5 | 10 | 6/6 |
| ch3 | 現狀拆形 | 2 | - | 113 | - | ✓ | 113 | 4 | 10 | 6/6 |
| ch14 | 統掃 | 1 | 18801 | 8830 | ✓ | ✓ | 187 | 6 | 7 | 6/6 |
| ch14 | 現狀拆形 | 2 | - | 171 | - | ✓ | 171 | 6 | 7 | 6/6 |
| ch2 | 統掃 | 1 | 18801 | 11956 | ✓ | ✓ | 145 | 7 | 27 | 6/6 |
| ch2 | 現狀拆形 | 2 | - | 136 | - | ✓ | 136 | 7 | 11 | 6/6 |

## 判定基準
- 3/3 統掃 JSON 解析成功；characters/terms 召回 ≥ 現狀 90%；digest 非空且 ≤200 字。
- 任一統掃截斷/解析失敗，或召回 < 90% → FAIL（退回 D2 拆形 + dialog 收斂案）。

**判定：PASS

## 附錄：迴歸測試（implement.md 步驟 6）

- `uv run pytest tests/ -x -q`：450 passed，1 failed。
- 失敗項 `tests/test_docx.py::TestDocxCliDefaults::test_format_docx_is_accepted` 為**既有失敗**（與本試點無關）：
  測試期望 `--format docx` 被接受，但 CLI 現行只支援 `epub / txt / html / markdown / pdf`（`不支持的輸出格式：docx`）。
- 本試點零產品代碼改動（`git status` 僅 task 目錄 untracked），故該失敗非本任務引入。
- 試點腳本 `pilot.py` 通過 `uv run ruff check`。
