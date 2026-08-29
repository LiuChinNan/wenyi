# 05 — review --chapter N（雙 digest）

**What to build:** `review` 加 `--chapter N`；`run_review` 加 `chapter: int | None`。工作項限該章段（`_pack_contiguous` 只餵章 N 段）；`BookEvidenceIndex` 建構不變（全書）。`ReviewRunStore.start/finish` 加 `subject_content_digest`（章）/`context_content_digest`（全書）欄位（新增不改舊欄位）。`RunStore` 加 `chapter_digest(ci)` helper；CLI review 執行前印 stale 提示（上次 review subject digest ≠ 現章 digest）。

**Blocked by:** 03

**Status:** ready-for-agent

- [ ] 單測：--chapter 只報該章 issue、record 含雙 digest、既有 review 測試不破
- [ ] stale 提示：polish 後舊 review subject digest 不匹配