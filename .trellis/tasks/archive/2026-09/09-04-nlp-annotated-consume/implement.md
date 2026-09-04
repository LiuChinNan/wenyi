# Implement — NLP annotated digest downstream consume

## Checklist（順序執行）

- [x] 1. `ingest/models.py`：`Segment.eff` + `annotated_or_empty`，單測（None/空/等源/含標/字面碰撞）。
- [x] 2. `nlp/digest.py`：`RENDER_VERSION="xner-v1"` + `nlp_digest_for_v2` 純函數（雙欄+窗口只+N），單測（加標僅[k..k+N]變、刪標變、改源變、他章改不變、空標退化）。
- [x] 3. `pipeline/translation.py`：`nlp_digest_map` 切 v2、`process_batch` 餵 `eff`、`chapter_term_snapshot` 切 `eff`、`load_translation_inputs` 快照保持 raw（歷史索引，已註明）；驗單章重譯窗口。
- [x] 4. `pipeline/polish.py`：sources 切 `eff` + stale 擋（任段 digest miss 即拋錯指引重譯）+ 洩漏斷言。
- [x] 5. review/qa：顯示切 `eff` + 輸出斷言無 `<X-NER`；`preparation.sample_text`/`understanding.py` 改調 `eff`（刪重複 `or`）。
- [x] 6. 洩漏網：polish/review 補 `strip_inline_ner`，單測殘標（完整/半截開/孤立閉）。
- [x] 7. 全量驗：`ruff check` 全綠 + `pytest tests/test_evidence_merge.py tests/test_overlay.py` 31 通過 + 單章 pipe（fake provider）`batch_skipped/batch_translated` 事件驗證。

## Validation

```bash
uv run ruff check trans_novel/ingest/models.py trans_novel/nlp/digest.py trans_novel/pipeline/translation.py trans_novel/pipeline/polish.py
uv run pytest tests/test_overlay.py tests/test_evidence_merge.py -q
```

## 風險與回滾點

- 高風險：`nlp_digest_map` 新舊鍵混用 → 舊值一律 miss，首跑全重譯一次（預期內，需告知）。
- 回滾：`eff`→`source`、`digest_fn`→舊函數各一行；polish before 快照回滾。
- 不做：assemble 舊 Translator 刪除、sidecar 遷移腳本、四 digest（cut）。

## Review gates

- 每步後跑對應單測；3 之後跑 implementation 自查（對齊/等長/空譯保護）；終點跑 `trellis-check`（另派）。
