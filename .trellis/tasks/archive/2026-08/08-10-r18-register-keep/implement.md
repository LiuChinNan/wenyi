# Implement — R-18 語域守恆：`prepare --nlp` + extractor 注入 + glossary refine

> 依 design.md 執行。每個階段有獨立驗收；完成後跑 lint + type-check。

## Phase 0：oracle 審查修復（與本任務同批次，先修紅燈）

**P0-1 同語言防呆**：`trans_novel/pipeline/orchestrator.py:385` 恢復 `_normalize_lang` 正規化比較（`ja` vs `ja-JP`）→ `tests/test_newfeatures.py:64-76` 回綠。

**P1 隨任務範圍一併修**（依 prd Review Context）：
- polisher source 傳遞：`Polisher.rewrite()` 擴充 `sources` 參數，先驗等長；`run_polish` 同步（不新增小 class/薄 wrapper）
- full-book review stale：`RunStore.latest_review_covering(chapter)` 取代 scope 全等判斷
- raw exception 落盤 → 只持久化穩定錯誤碼 + exception type（CLI 顯示受控訊息）
- reviewer issue type：prompt 新增項併入 `mistranslation` 子類；允許類型單一常數
- extractor source/target 出現於輸入的 deterministic 驗證，未命中 reject

**驗收**：`uv run pytest -q` 全綠（目前 1 failed，450 passed）。

## 前置確認（環境）

- [x] hanlp 2.1.3 + torch 2.6.0 已裝於 base env（.venv symlink 指向 miniconda base）
- [x] transformers 已 pin 4.54.1（<4.55，encode_plus 恢復）——spike 實測 zh/ja MTL 皆正常
- [x] 模型快取：zh CLOSE_ELECTRA(114MB)、ja NPCMJ(398MB) 已下載 ~/.hanlp

## Phase 1：RunStore + nlp JSON 存檔

**檔案**：`trans_novel/pipeline/runstore.py`

1. 加 `nlp_dir` property（模式照 `source_dir`，runstore.py:174-177）
2. 加 `nlp_path(ci)`（模式照 `chapter_path`，runstore.py:170-172）
3. 加 `save_nlp_chapter(ci, data)` 原子寫（模式照 `save_chapter`，runstore.py:247-249）
4. 加 `load_nlp_chapter(ci) -> dict | None`（缺檔回 None，不拋錯）

**驗收**：單元測試或 REPL——`save_nlp_chapter(0, {...})` → 檔案在 `nlp/ch0.nlp.json`；`load_nlp_chapter(0)` 回原 dict；`load_nlp_chapter(99)` 回 None。

## Phase 2：HanLPRunner（新模組）

**檔案**：新增 `trans_novel/nlp/__init__.py` + `trans_novel/nlp/runner.py`

1. `HanLPRunner(source_lang)`：
   - 模型註冊表 dict：`{"zh": "CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_SMALL_ZH", "ja": "NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA"}`
   - 不支援語言 → raise `UnsupportedLanguageError`（新例外，放 `trans_novel/nlp/errors.py` 或共用例外模組）
   - lazy load + 進程內單例（`@lru_cache` 或 module-level cache）
2. `parse_segment(source) -> {tok, pos, ner}`：
   - zh：`r["tok/fine"]`, `r["pos/ctb"]`, `r["ner/msra"]`（MTL 輸出 keys）
   - ja：`r["tok/fine"]`, `r["pos/npcmj"]`, `r["ner"]`
   - 空段回 `{"tok": [], "pos": [], "ner": []}`
3. `aggregate_chapter(segments) -> {nouns, entities}`：
   - nouns：POS 以 N/NPR/NN 開頭（zh）或 N/NPR（ja）的 token 計數，top N（建議 50）
   - entities：ner 三連（term, type, span）去重計數
   - 只留長度 ≥2 的 token（濾單字雜訊）
4. `run_document(doc, store, progress)`：逐章逐段 parse → `store.save_nlp_chapter(ci, ...)`；進度回報

**驗收**：spike 腳本改用 runner——跑那些年 ch2 + 全裸書 ch2，`lexical_evidence.nouns` 含 肉棒/クリトリス 等。

## Phase 3：prepare --nlp

**檔案**：`trans_novel/cli.py` + `trans_novel/pipeline/orchestrator.py`

1. CLI `prepare` 加 `--nlp` flag（cli.py:558-566）→ `_prepare_impl(input, nlp=...)` → `orch.prepare(input, nlp=...)`
2. `Orchestrator.prepare(input_path, *, nlp=False, progress=None)`（orchestrator.py:441）穿透
3. `_prepare_locked` 初始化完成後（manifest 落盤後，orchestrator.py:532-552 附近）：
   - `if nlp:` → 建 runner → 不支援語言 → console 警告 + 跳過（不失敗）
   - 逐章 parse + save（進度條）
   - 事件 log `nlp_parse_completed`（chapters、skipped_lang）
4. **續跑**：`store.exists()` 分支（orchestrator.py:495-497）不重跑 NLP

**驗收**：`trans_novel prepare <那些年> --nlp` → state 目錄出現 `nlp/ch*.nlp.json`、事件 log 有 `nlp_parse_completed`、無 nlp flag 時行為不變。

## Phase 4：extractor 注入

**檔案**：`trans_novel/agents/prompts.py` + `trans_novel/glossary/extractor.py` + `trans_novel/pipeline/orchestrator.py`

1. `GLOSSARY_EXTRACTOR_USER` 加 `$nlp_annotations` 段（空值退化，prompts.py:404-415）
2. `extractor.extract(..., nlp_annotations=None)` 穿透 render（extractor.py:84-118）
3. `extract_and_store(..., nlp_annotations=None)` 穿透（extractor.py:201-245）
4. `_extract_batch_glossary`（orchestrator.py:1531-1560）：`store.load_nlp_chapter(chapter)` → 取 `lexical_evidence` → 序列化注入文字 → 傳入；缺檔/None → 不注入
5. prompts.py `_DEFAULTS` 加新模板 key（若有新模板；本例僅改 USER 模板變數，不需新 key）

**驗收**：跑 translate 單批（或 mock）→ 有 nlp 檔案時 user prompt 含「源文 NLP 標註」段；無檔案時輸出與改前 byte 相同。

## Phase 5：glossary refine

**檔案**：`trans_novel/agents/prompts.py` + 新 `trans_novel/glossary/refiner.py` + `trans_novel/cli.py`

1. prompts.py 新模板 `GLOSSARY_REFINE_SYSTEM/USER` + `_DEFAULTS` key（模式照 GLOSSARY_HISTORY，prompts.py:417-433）
2. 新 `glossary/refiner.py`：`Refiner(client, config)`
    - `research(source, existing_entry_context="") -> RefineSuggestion | None`：組 prompt → `_ask_json`（tier="fast" 或標準）→ 回 {source, target, reading, aliases, note, rationale}；`source` 是 glossary PK
   - `apply(store, suggestion, chapter=None)`：`store.upsert_term(...)` 回寫
3. CLI `glossary refine`（glossary_app，cli.py:707-784 附近）：
   - `--source` 必填（缺省列出 open conflicts 供挑選）
   - `--input` 定位書（`_runstore_for` 模式）；`--target` 預填；`--yes` 跳過確認
   - 顯示建議（source/target/note/rationale）→ 確認 → 回寫 → 印結果（inserted/conflict/unchanged）

**驗收**：`glossary refine --source クリトリス --input <全裸書> --yes` → glossary.db 更新；與既有 `glossary resolve` 互動正常（conflict 機制）。

## Phase 6：全量檢查

1. `ruff check` + `ruff format --check`（或專案 lint 命令）
2. `python -m pytest`（或專案測試命令）——至少既有測試不破
3. 手動端到端：那些年 `prepare --nlp` → translate ch2 單批 → 檢查 glossary 抽取含源文名詞
4. 退化驗證：刪 nlp 目錄 → translate 行為與改前一致

## Review Gates

- Phase 1-3 完成 → 先驗 `prepare --nlp` 端到端再進 Phase 4
- Phase 6 前每次修改跑 lint + type-check
- 最後由 trellis-check 對 spec 檢查

## Rollback

- 全部新增檔案可刪；既有檔案改動皆為「加參數（預設 None/False）+ 模板段（空值退化）」——還原 = 移除參數/段
- transformers pin 是環境變更；若要還原 5.12.0，僅影響 HanLP（repo 無 transformers 依賴）

## 驗收總表（接 handoff 0810_1928 補齊）

### test_nlp_real.py 歸屬決議（item 3）
- **結論**：`tests/test_nlp_real.py` 留在 **r18-register-keep** 驗收。
- 理由：該檔測的是本任務交付的 `nlp/runner.py`（HanLPRunner 聚合/語言防呆）+ `extractor` 注入路徑（真實小說源文 → `lexical_evidence` → prompt 注入），正是 Phase 2/4 的產出；與 `r18-seed-glossary`（regex/seed，模型無關）分工不變。

### 依賴版本（item 4，實測基線）
- `hanlp 2.1.3` / `torch 2.13.0` / `transformers 4.57.6`（`<5`，`encode_plus` 在 5.x 被移除 → zh 模型 AttributeError）。
- pyproject `nlp` extra 已加：`["hanlp>=2.1,<3", "transformers>=4.27,<5", "torch>=2.0"]`；`uv.lock` 已更新。
- harness 驗收：`uv sync --extra nlp`。

### 真實 NLP 基線（item 4）
- `tests/test_nlp_real.py`：6 測試全綠（zh《那些年》ch4、ja《美人課長》ch4 真實源文；含 `run_document` 端到端落盤）。
- 全套件基線：`479 passed + 6 真實 NLP` 無回歸。
- 執行：`uv run pytest tests/test_nlp_real.py -v`（首次跑會下載模型到 ~/.hanlp，需數分鐘）。

### 接手者下一步（原 handoff 建議，已併入上）
1. ~~檢視 test_nlp_real.py 歸屬~~ → 決議留本任務（見上）。
2. ~~依賴版本 + test_nlp_real 基線補 prd/implement 驗收段~~ → 已補（prd Acceptance + 本節）。
3. 完成 Phase 6 全套件 + `ruff check` 收尾 → 見 Phase 6。