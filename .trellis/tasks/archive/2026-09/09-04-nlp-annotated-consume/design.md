# Design — NLP annotated digest downstream consume

## 架構與邊界

- 顯示層：`ingest/models.Segment.eff` property（`source_annotated or source`），`annotated_or_empty` helper（`or ""`）。僅 prompt/取樣/快照用。
- 戳記層：`nlp/digest.py: nlp_digest_for_v2(segments, i, n, render_version)` 純函數，輸入為 `(source, annotated_or_empty)` 序列，`\x00` 分隔 + 長度前綴防 `<X-NER` 字面碰撞。`v="xner-v1"` 常數，render schema 變即 bump。
- 消費層：`pipeline/translation.py`（`nlp_digest_map` 重算 + `process_batch` 餵 `eff` + `chapter_term_snapshot` 切 `eff`）；`pipeline/polish.py`（sources 切 `eff` + stale 擋）；review/qa（顯示切 `eff` + 洩漏網）。
- 不碰：`nlp/runner.analyzer_id_for`、sidecar 有效性、`assemble/translator.py` 舊分叉（標 DEPRECATED 另案刪）。

## 資料流與契約

- `nlp fix` → manual dict → `apply_manual_ner` 全量重寫 `source_annotated`（渲染=source 則清空，保證 `annotated_present ⟹ annotated != source` 單射）。
- translation 讀章 → `digest_map=nlp_digest_map_v2` → `_retainable=target非空 AND meta.nlp_digest==map` → `_resume_batches(..., retainable)` 按 `len(source)` 切分 → 失批次重譯（`eff` 進 LLM）→ 寫 `meta.nlp_digest` + `polished=False` → 落盤。
- polish 讀章 → 若 `digest_map` 存且任段 stale → 拋錯指引先重譯；否則 `eff` + target 進 `Polisher.rewrite`。
- review/qa 讀 `eff`，跑後斷言輸出無 `<X-NER` / `</X-NER`。

## 相容與遷移

- 舊 `meta.nlp_digest`（tok 基）視為 miss（自然重譯一次），不寫遷移腳本；`source_annotated=None` 老章 `eff=source` 退化 byte 一致。
- `manual_identity`/全局 `dict_identity` 不進新 digest（防過度失效）；跨章改只影響本章窗口。
- `content_digest`（polish 快照）不動。

## 取捨

- 打包按 `len(source)` 凍結：批次穩 vs 標籤重時偶超預算（`align_retry_limit`+逐段兜底 cover）。
- review/qa 無自 digest：少三套語義，代價是 review 全量重跑（相對便宜，接受）。
- `v` 常數：schema 變全失效一次，換可辨性。

## 回滾

- `eff` 切回 `source` 一行；`digest_fn` 切回舊 `nlp_digest_for` 一行；`meta.nlp_digest` 舊值仍在則自然 retain。before 快照（polish runstore）即回滾源。
