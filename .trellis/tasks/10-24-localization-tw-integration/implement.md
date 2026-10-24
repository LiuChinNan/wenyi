# Implement: per-stage 規範注入 + regional 參考詞庫（v4）

唯一交付：stage manifest 注入機制 + regional sqlite 參考詞庫 + 逐批 grep 命中行注入。
主契約（prompts.py:10-16）：載入內容一次執行內恆定；fail-open 不 raise；`render()` 簽名不動。
順序：一次一 agent 串行；每 stage 完成即驗證。

## Stage 0 — 語言指南（獨立，先落地）

- [x] `trans_novel/agents/langprofile.py` `translate_guidance`：新增 `src == "zh"` 分支，6 條短而硬規則（<600 字），包含具體台灣用語示例與「不得只做字形轉換」；`ja`／`en` 分支 byte 不變。
- [x] `tests/test_newfeatures.py::TestLanguageProfile`：新增 zh guide 具體標記與長度斷言；ja/en 不得洩漏 zh 規則。
- [x] 驗證：`uv run pytest tests/test_newfeatures.py::TestLanguageProfile -q`；`uv run ruff check trans_novel/agents/langprofile.py tests/test_newfeatures.py`。不改任何 prompt 模板。

## Stage 1 — regional 模組（先測後掛，零行為影響）

- [x] 新 `trans_novel/regional/loader.py`：resolve vendor 路徑 → 讀 9 份文件（id 對映見 design §2 表）→ `dict[file_id] → text`；SKILL 去 frontmatter；lru per-process。
- [x] 新 `trans_novel/regional/manifest.py`：`compile_stage(stage, docs, stage_files) → str`（shell 開頭＋文件並序拼接；未知 file_id → ValueError 配置錯；單檔缺失 → 跳過+警示；全缺 → 空串）。
- [x] 新 `trans_novel/regional/store.py`：sqlite3 WAL（同 glossary 慣例）；lean schema `regional_terms(pair, source, target, domain)`＋`PRAGMA user_version=1`（無 meta/status/aliases/seed_source）；`seed_from_vendor(db, vendor_path)` 全量重建、預設寫入 `zh->zh_TW`（vocabulary.md＋linguipedia-cross-strait.md），`ja->zh_TW` 只接受 curated/test-fixture seed；row 校驗（pair 允許值、鍵≤64、target 無假名/々/含日文括註、去重）；`rows_in(pair, text, limit)` 先按 pair 過濾再匹配，多寫法各一列。`zhconv` 可用時 seed 簡體來源變體；缺它則警告、不偽造。
- [x] CLI：`trans-novel regional-build [--vendor path] [--db path]`（建/重建 config 指定的同一個 DB）。
- [x] 驗證：`uv run pytest tests/` 全綠（新增 loader/manifest/store 常規單測——**僅 prompt 模板本身不新增單測檔**）；`uv run ruff check trans_novel/ tests/`；`uv run trans-novel regional-build --db <temp>` 冒煙 → row 數計流通＋重跑 idempotent。

## Stage 2 — runtime 接線 + config

- [x] `config.py`：新鍵組 `regional.*`（vendor_path/db_path/target_langs/max_rows_per_batch/stage_files）；`db_path` 為本功能唯一的參考 DB 路徑；`from_dict` 解析。
- [x] `PipelineRuntime.__init__`：一次組 `RegionalContext` 快照（runtime 實例，不讀全域）；只使用 config 指定的同一個參考 DB；`_attach_regional` 掛 block/lookup 到 translator/reviewer/polisher/extractor/analyzer。
- [x] `agents/base.py`：`regional_block`／`regional_lookup` attr＋append-only helpers（預設空）。
- [x] 驗證：`uv run pytest tests/ -q`；ruff；fake 冒煙 `translate_batch` 含/不含 regional 區塊與 disabled 行為。

## Stage 3 — agent 注入點

- [x] translate：`translator.py` `_call_batch` system append `self.regional_block`（位於既有 NLP/INLINE/PRAGMATICS 追加**之前**，保持追加順序 byte 穩定）；user append 命中 rows（pair=f"{src}->{tgt}"，grep 當批源文，零命中不改 user）。
- [x] title：`translation.py` `render_title_batch` system append＋user 命中 rows（title translator 繞過 Agent，直接取 runtime snapshot）。
- [x] review：`reviewer.py` `review_result` system append＋user append（同 pair grep sources+targets）；`ReviewAgentLoop`／`ReviewConflictArbiter` 加 optional regional；`ReviewFixer` 由 workflow 掛 block/lookup。
- [x] polish：polisher/expand/drill 三 system append；glossary 族 extractor/history＋analyzer canonicalize/vote×2 system append；Refiner/GlossaryMerger helper 已備但 CLI 未掛（已知缺口）。
- [x] 驗證：fake-client 在 100,000/請求下，translate 完整組＋20 段 user 實測 `est_input=48,303`、餘裕 51,697；all-9 不作 translate 配置；關閉 config 時 test 斷言不含 regional 區塊。

## Stage 4 — spec 記錄

- [x] 新 `.trellis/spec/backend/regional-injection.md`：機制/config/單一雙向 schema/pair 選擇與過濾/KILL override 脈絡。
- [x] `backend/index.md` 掛條目；`prompts-conventions.md` 增補 append-only 注入契約（§23）；`database-guidelines.md` 增 regional 參考庫記錄。
- [x] 驗證：`uv run pytest tests/` 全綠；`uv run ruff check` 無新錯。

## Review gates

- Stage 3 後：人工讀渲染 system（文件齊、殼在前、無 frontmatter 殘留）＋渲染 user rows sample。
- Stage 4 後：真書 `--chapter 1` 慢跑（marker: integration）→ 主上目視譯文標點/用語；此為 shell 效果實測（空想條款）。
- 完成前全 suite：`uv run pytest tests/`＋`uv run ruff check`。

## Rollback

- 卸 `regional:` config 鍵 → runtime snapshot 全空 → 所有注入短路，行為=現行（fail-open 已測）。
- DB 誤報 → `max_rows_per_batch: 0` 關閉 rows，僅留知識文件。
- 各 stage 獨立 revert；regional/ 模組整包可移除（無外部逆向依賴，architecture boundary 測試守門）。

## Stop rule（承接 design §6）

裁文件 → 關 rows → 凍結 stage，三段降級；任何殼失效證據回填 design §7 表。
