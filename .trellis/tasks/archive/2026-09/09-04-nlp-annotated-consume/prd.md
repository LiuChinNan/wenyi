# NLP annotated digest downstream consume

## Goal

`nlp fix` 渲染 `<X-NER>` 至 `source_annotated` 後，translation/polish/review/qa 統一消費標注真相，且僅重做受影響句（只+N），不全書重翻。

## Requirements

- R1 顯示單一入口：新增 `Segment.eff`（`source_annotated or source`），translation/polish/review/qa prompt、風格取樣、術語快照只調它；`_needs_translation` 仍看 raw `source`。
- R2 戳記改結構：`nlp_digest[i]=sha256(v + window[i-N..i] of (source \x00 annotated_or_empty))`，N 沿用 `rolling_context_segments`；丟全局 `dict_identity`，只留渲染版 `v`；舊 tok/pos/ner digest 標 LEGACY。
- R3 單一戳記級聯：translation retain=`target非空 AND meta.nlp_digest==重算值`；重譯置 `polished=False`；polish 消費 `eff` 不自建 digest，translation stale 時擋（報錯去重譯）；review/qa 消費 `eff`，translation DONE+annotated 變則標 stale 重跑。
- R4 批次穩定：打包/續跑切分按 `len(source)` 凍結，不按 `len(eff)`；`strip_inline_ner` 洩漏網補齊 polish/review。
- 非目標：HanLP sidecar 有效性（`analyzer_id`）不動；`render_source_annotations(tok/pos)` 留 debug 不進 prompt；不動 assemble 舊 Translator（待刪分叉另案）。

## Acceptance Criteria

- [x] 單章改一 NER → 僅 `[k..k+N]` 失效重譯，`[k-1]` 保留，前綴緩存命中（事件 `batch_skipped/batch_translated` 為證）。
- [x] 刪標（apply 清空）同上觸發重譯；改 source 未重跑 apply → stale 必爆（不誤 retain）。
- [x] polish 在 translation stale 時拒絕靜默潤舊譯；review/qa 輸出不含 `<X-NER>` 殘留。
- [x] 全局 manual 改他章 → 本章窗口未變則保留（無過度失效）。
- [x] `ruff` + 相關 `pytest` 綠。

## Notes

- Keep `prd.md` focused on requirements, constraints, and acceptance criteria.
- Lightweight tasks can remain PRD-only.
- For complex tasks, add `design.md` for technical design and `implement.md` for execution planning before `task.py start`.
