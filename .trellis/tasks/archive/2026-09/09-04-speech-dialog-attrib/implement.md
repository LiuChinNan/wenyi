# Implement — Character pragmatics fields + dialog attribution

## 執行順序（依賴由上而下，不可並行寫同檔）

- [ ] 1. analyzer pragmatics 抽取：把 `_SPEECH_FIELDS`/`speech` schema 改成 `_PRAGMATICS_FIELDS`/`pragmatics` 7 欄白名單；chapter/book prompt 用語言學 guideword；禁 `jishou/keigo/habits` 主欄；vote merge 納 pragmatics 投票。驗：單章 analyze→`pragmatics` 出現，舊 `speech` 不再產出。
- [ ] 2. dialog 預填：保留已實作 speaker+conf `meta` 流程與 mixed/confirmed 跳過；不改落盤格式。驗：未跑 fix 前 batch 輸入已帶 `meta.speaker`。
- [ ] 3. `speech fix` CLI：保留已修列表＋stdin 選號可更正 speaker、`--idx ch/seg` 單錨，寫回 chapters，provenance=human，confirmed 鎖定。驗：`--chapter` 列段正確；重跑冪等；confirmed 不被 AI 覆蓋。
- [ ] 4. translator 注入：batch 攜 characters.pragmatics＋seg speaker；prompt 用 target language `target_voice` 重生成語氣；unresolved/mixed 走預設語域。驗：与野≠柊木，OL 丁寧不串味（3 組最小對比）。
- [ ] 5. polish/review 注入＋reviewer 核表（tenor/deixis/stance/act/modality/register/target_voice 逐句核改寫）。驗：故意串味輸入被改回。
- [ ] 6. QA 告警計數 `pragmatics_mismatch`（exit 0）。驗：計數準，管線不阻斷。

## 驗證命令

```bash
uv run pytest tests/ -x -q
uv run ruff check trans_novel/
python3 ./.trellis/scripts/task.py validate 09-04-speech-dialog-attrib
```

## 風險檔與回滾點

- `agents/analyzer.py`（_CHARACTER_FIELDS 白名單／投票）：移除 speech，改 pragmatics；回滾刪 pragmatics 白名單。
- `ingest/models.py`：不動（meta 自由 dict）；若動即錯。
- `pipeline/runstore.py`：只用既有 `chapter_path` 讀寫；不改落盤格式。
- `cli.py`：新命令獨立函式，不碰 `nlp fix` 舊路徑。
- 回滾總開關：pragmatics 缺即 unresolved 路徑，行為等同今日。

## 開工前檢查（before start）

- `prd.md` 收斂 pass 已跑（無重複事實、無殘留 TBD 段）。
- `implement.jsonl` / `check.jsonl` 各 ≥1 條真實條目（seed 不算）。
- 用戶已 review design＋implement 或明確批准。

## 2026-09-05 設計變更：speech → pragmatics

- 舊 flat `speech={jishou,keigo,habits}` 被用戶指出「too fit Japanese / useless」，設計撤回。
- 新方向：`pragmatics={tenor,deixis,stance,act,modality,register,target_voice}`。
- 已完成的 dialog attribution 與 `speech fix` CLI 行為可保留；analyzer/prompt/render/QA/測試需按新 schema 重做。
- 最終驗證 = 跑 `uv run pytest tests/test_speech_qa.py tests/test_dialog_prefill.py tests/test_speech_fix_cli.py tests/test_analyzer_speech.py tests/test_translator_nlp.py -q` + `uv run ruff check trans_novel/`。
- 未跑綠前不謊稱「全綠」；上方 checklist 重新開放，待重實作。
