# understand 步驟參數化與X-NER渲染消費

## Goal

`understand` 從一次性全量預掃變為可重跑/可重入：按 agent 職能拆 3 步，每步 CLI 參數可單跑、可組合，帶新數據重入；各 LLM 輸入消費 X-NER 渲染文本（`Segment.eff`），原文只留校驗/回退。

## Background

- 入口：`cli understand --chapters` → `_understand_impl`（`cli.py:1256-1305`）→ `Orchestrator.run_understanding`（`orchestrator.py:503-537`）→ `ensure_understanding(options)` → 預設 `understanding_fn = UnderstandingService.build`（`preparation.py:59`）。
- `build()` 內按 agent 職能：extract（`analyze_chapter_once` 統掃 digest+scope，`understanding.py:245-506`，輸入已用 `s.eff`）、dialog（`_prefill_dialog → attribute_chapter`，候選判定用 `seg.source`，`dialog_attribution.py:188,199`）、reduce（canonical＋bible＋style＋glossary＋synopsis 打包；migrate 為 reduce 前置；purge/titles 不進）。
- X-NER 已吃渲染處：extract 主路 `s.eff`、`sample_text(labeled)`、analyzer system 恆掛 `INLINE_ANNOTATION_RULE`；未吃處：fallback 舊預掃 `s.source`（`preparation.py:381`，本次不動——`understanding_fn` 預設非空，走不到）、dialog LLM payload、purge 語料/`_is_meta_chapter`（結構判定，留原文軌）。

## Requirements

- R1：`understand` 新增三組 `translate` 式開關 `--extract/--no-extract --dialog/--no-dialog --reduce/--no-reduce`（`bool|None`，`None`＝預設全開）；可單關、可組合；全關 → usage error（exit 2）。
- R2：`--chapters` CSV 語義不變（限定 recovery 範圍；範圍外 0 LLM）；`empty_confirmed` 重試預設 True 不變；無 `--force`（主上定案）。
- R3：LLM 輸入統一 `eff` 語義——extract 已是；dialog 候選門控仍看原文標點，送 LLM 的 payload 切 `eff`；reduce 吃 digest/證據（間接得益）。
- R4：校驗軌聲明——`normalize_chapter_evidence` 字面命中校驗用原文；指紋輸入用 `eff` 窗口（`apply-nlp` 更新後自動失效重投，無需 flag）。
- R5：預設全開 invocation 與現行 byte-identical（含 `concurrency=1` 事件序、各 digest 門控、`analysis.json` 逐位元不變）；跳過的步驟記事件（`extract_skipped/dialog_skipped/reduce_skipped`）。
- R6：新數據重入＝同 `run_dir` 重跑（重 `prepare`＋`apply-nlp` 後 `source_annotated` 就地更新，指紋自動驅動重投）。

## Acceptance Criteria

- [ ] `understand --help` 列出三組開關；`--no-extract --no-dialog --no-reduce` 全關 exit 2。
- [ ] 單關任一步，其餘步驟正常跑；指定章外 0 LLM 請求（既有門控）。
- [ ] 同證據重跑 `analysis.json` 逐位元不變；`apply-nlp` 改標註後重跑只重投受影響章/角色。
- [ ] 有 `source_annotated` 時 extract/dialog 提示詞實際送入渲染文本；無標註回退原文。
- [ ] `uv run ruff check .` 全綠；相關既有測試全綠（不為 prompt 模板新增專門單元測試）。

## Out of Scope

- `purge`／`titles` 不進 `understand` 參數；`migrate` 不單列（併入 reduce 前置）。
- `--only` 快捷、`--sentence` 級粒度：日後再加。
- fallback 舊預掃（`understanding_fn=None`）的 `s.source` 不動。
- prompt 模板文字不改（只改送入的 source 字串）。

## Technical Notes

- 詳見 `design.md`（雙軌聲明、分支點、相容性）與 `implement.md`（執行順序、驗證命令）。
