# implement — 單lane串行執行計畫

> 硬約束：一次只派一個 agent；prompt 不寫單元測試（靠既有迴歸守衛）。

## 1. 定位 lane（trellis-research / explorer 單發）

- [ ] 統計：`analysis.json characters` 數、`dialog_char_filter` 事件、候選段數（`_is_candidate` 跑全書 source）、`dialog_fingerprint` 存在率。
- [ ] 驗證指令：
  - `python3 -c "import json;print(len(json.load(open('state/<book>/analysis.json')) .get('characters',[])))"`
  - 候選掃描腳本（復用 `_is_candidate`，禁手寫正則）。
  - `rg "dialog_prefill|dialog_preflight_abort|dialog_truncation" state/<book>/usage.json`（或 log）。
- [ ] 產出：`research/dialog-root-cause.md`（唯一根因 + 證據命令輸出）。
- Review gate：根因無證據不進修復。

## 2. 修復 lane（trellis-implement 單發）

- [ ] 按 research 修一處；保留形狀口徑與冪等語意。
- [ ] 單章 proof：選引號密度最高章跑 `--chapters <i> --no-extract --no-reduce` 驗 auto>0。
- [ ] 驗證：`uv run ruff check <touched>`；`uv run pytest tests/ -k "dialog or understand"`。
- Review gate：全書重跑前單章 proof 必須過，否則停。

## 3. 全量 + check lane（trellis-check 單發）

- [ ] 全書 `understand --no-extract --no-reduce`（或最小必要 flags）重跑 dialog。
- [ ] 計數驗收：有 speaker 段中 `speaker非null` 比例 + `auto` 數；confirmed/mixed 零降級抽查。
- [ ] 末輪 full-scope：`get_context.py --mode packages` 列層，讀各 index Quality Check。
- [ ] `uv run ruff check .` + `uv run pytest` 全綠。

## 回滾點

- 每 lane 前 `git status --porcelain` 快照；state 重跑前時間戳備份 chapters。
