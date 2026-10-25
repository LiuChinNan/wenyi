# Implement: per-stage 規範注入 + regional 參考詞庫（v4）

唯一交付：stage manifest 注入機制 + regional sqlite 參考詞庫 + 逐批 grep 命中行注入。
主契約（prompts.py:10-16）：載入內容一次執行內恆定；fail-open 不 raise；`render()` 簽名不動。
順序：一次一 agent 串行；每 stage 完成即驗證。

## Stage 0 — 語言指南（獨立，先落地）

- [x] `trans_novel/agents/langprofile.py` `translate_guidance(src, tgt=...)`：`zh` 高熵規則、`en` 情態/慣用語/語域、`ja` 敬語/性別語/主語省略/和制漢語；`ja`／`en` 在 `tgt=zh_TW` 時加「中文中介→台灣用語」pivot 規則，`tgt=zh` 不加。
- [x] `prompts.py` `TARGET_ZH_TW_RULE` + `$target_usage`：只對 zh_TW target 注入 translator／reviewer／review-agent／arbiter／fixer／polisher×3／title system。
- [x] `tests/test_newfeatures.py::TestLanguageProfile`：三 pair 高熵標記、pivot gate、target_usage 只對 zh_TW 注入。
- [x] 驗證：`uv run pytest tests/test_newfeatures.py::TestLanguageProfile -q`；`uv run ruff check`。`tgt=zh` 不注入 zh_TW 規則。

## Stage 1 — regional 模組（先測後掛，零行為影響）

- [x] 新 `trans_novel/regional/loader.py`：resolve vendor 路徑 → 讀 9 份文件（id 對映見 design §2 表）→ `dict[file_id] → text`；SKILL 去 frontmatter；lru per-process。
- [x] 新 `trans_novel/regional/manifest.py`：`compile_stage(stage, docs, stage_files) → str`（shell 開頭＋文件並序拼接；未知 file_id → ValueError 配置錯；單檔缺失 → 跳過+警示；全缺 → 空串）。
- [x] 新 `trans_novel/regional/store.py`：sqlite3 WAL（同 glossary 慣例）；lean schema `regional_terms(pair, source, target, domain)`＋`PRAGMA user_version=1`（無 meta/status/aliases/seed_source）；`seed_from_vendor(db, vendor_path)` 只替換 `zh->zh_TW`（保留 curated ja）、預設寫入 vocabulary.md＋linguipedia-cross-strait.md；`ja->zh_TW` 只接受 curated/test-fixture seed；row 校驗（pair 允許值、鍵≤64、target 無假名/々/含日文括註、去重）；`rows_in(pair, text, limit)` 先按 pair 過濾再匹配，多寫法各一列。`zhconv` 可用時 seed 簡體來源變體；缺它則警告、不偽造。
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
- [x] review：**預設不注入 vendor 文件，也不注入 regional rows**；`Reviewer` 只保留專案 glossary/user 與本地規則；review loop/arbiter/fixer 同樣不載 rows。測試以 `system < 6000` 防回歸。
- [x] polish：polisher/expand/drill 三 system append（僅 opt-in）；glossary 族 extractor/history＋analyzer canonicalize/vote×2 system append（僅 opt-in）；Refiner/GlossaryMerger helper 已備但 CLI 未掛（已知缺口）。
- [x] 驗證：fake-client 在 100,000/請求下，預設 translate（stage_files={}）實測 `est_input=2,788`、餘裕 97,212；review system 1,919 chars；all-9/challenges 不作配置；關閉 config 時 test 斷言不含 regional 區塊。

## Stage 4 — spec 記錄

- [x] 新 `.trellis/spec/backend/regional-injection.md`：機制/config/單一雙向 schema/pair 選擇與過濾/KILL override 脈絡。
- [x] `backend/index.md` 掛條目；`prompts-conventions.md` 增補 append-only 注入契約（§23）；`database-guidelines.md` 增 regional 參考庫記錄。
- [x] 驗證：`uv run pytest tests/ -m 'not slow and not integration'` 全綠；`uv run ruff check` 無新錯；2 個 Strata live smoke blocked（需 API key/endpoint）。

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
