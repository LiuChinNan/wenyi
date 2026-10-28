# Implement — 行內編者註記層 editor notes（preset 驅動）

執行原則：一次只派一個 agent，串行；每步驗證通過才進下一步。回滾 = config 總閘 off（純新增 + 新鍵預設 off，不改既有檔案行為）。

## Step 1 — Preset registry + EditorNote model + 三閘校驗（無 LLM）

- [ ] 新檔 `trans_novel/agents/editor_notes.py`：`EditorNote` model、`EditorNotePreset` dataclass、`EDITOR_NOTE_PRESETS` registry（兩首發 preset，§design §2 文案）、`EDITOR_NOTE_KINDS_BY_KEY`（preset:kind 1:1，重複 kind import 時 fail）、`validate_editor_notes(raw, source, enabled_kinds) -> list[EditorNote]`（三閘）。
- [ ] 測試 `tests/test_editor_notes_validate.py`（確定性邏輯）：命中/捏造 quote/控制字符/未知 kind/未知 preset/非白名單欄位/空列表。
- 驗證：`uv run pytest tests/test_editor_notes_validate.py -q` → 全綠。

## Step 2 — Config（總閘 + 分閘 fail-loud）

- [ ] `config.py` language 區塊：`editor_notes: bool`、`editor_presets: dict[str, bool]`；未註冊 key / 非法值 ValueError（模式同 emotion_gain fail-loud）；`enabled_editor_note_kinds()` helper（總閘 off → 空集）。
- [ ] 測試：yes/no、缺省、未知 preset key、非法值、preset 全關 → 空集。
- 驗證：`uv run pytest tests/ -q -k "config or editor_notes"` → 全綠。

## Step 3 — Prompts + Agent（persona 身份句）

- [ ] `agents/prompts.py`：偵測批 prompt（cheap、json_mode、候選 kind 列表）+ 生成批 prompt（strong、json_mode；身份段 = `$editor_note_persona_clause` + `$editor_note_action_clause`，就地替換禁前置；action_clause 明令僅註記層）。**不寫 prompt 專用單元測試**。
- [ ] `agents/editor_notes.py` 新增 `EditorNoteAgent(Agent)`：`detect(batch, kinds) -> 候選`、`generate(segment, preset) -> list[EditorNote]`；走 `Agent._ask_json` 回退。
- [ ] 測試：fake provider 最小整合（固定 JSON 回傳 → 候選 → 生成 → validate 通過）。
- 驗證：`uv run pytest tests/test_editor_notes_agent.py -q` → 全綠。

## Step 4 — Pipeline run + hook + CLI 指令

- [ ] 新檔 `pipeline/editor_notes_run.py`：`run_editor_notes(runtime, chapters=None)`——逐章偵測→按 kind 分組生成→三閘→meta 寫入（kind ∈ 啟用集幂等替換，其他 kind 保留）→章末持久化；`_ask_json` 失敗記事件續跑。
- [ ] orchestrator：`run_review` 後掛 hook（config 啟用時）；`measure_stage_call` 慣例。
- [ ] `cli.py`：新指令 `editor-notes`（面板「主要流程」，prepare-nlp 模式；`--chapter` 可選）。兩入口共用 run 函數。
- [ ] 測試：fake runtime 跑一章（2 段命中、1 段已有同 kind 註記 → 替換不累積；1 段 disabled kind 註記 → 保留）。
- 驗證：`uv run pytest tests/test_editor_notes_run.py -q` → 全綠。

## Step 5 — Assemble 渲染

- [ ] 新檔 `assemble/editor_notes_render.py`：啟用 kind 過濾（關閉 preset 的殘留註記不渲染）→ epub noteref + 章末 aside（兩路徑共用 helper、降級段尾行內）→ txt `〔{marker_label}：{text}〕`（bilingual 只掛譯文側）→ about 頁前說明段。
- [ ] 測試：epub 含 `epub:type="noteref"` 與章末 aside；txt 兩種標籤；總閘 off → 輸出 byte-identical；disabled preset 註記不渲染。
- 驗證：`uv run pytest tests/ -q -k "editor_notes or assemble"` → 全綠。

## Step 6 — 全量回歸 + 實書抽驗

- [ ] `uv run pytest` 全綠（既有 byte-identical / 子串迴歸不破）。
- [ ] 實書一章 dry run：總閘 off vs on（兩 preset）對照；檢查 prd 驗收 1–6。輸出與命令記入本檔備註。
- [ ] architecture self-check：契約不破清單（target 不變、polish 等長、review 判準、postprocess、annotation 子系統零接觸）。
- [ ] `code-review` skill 審全 diff；`trellis-update-spec`：prompts-conventions 新 §（editor notes preset 契約）+ backend/index.md 掛行。

## Review gates

- Step 3 後：persona/prompt 文案 self-check 對照 prompts-conventions gotcha 清單。
- Step 6 後：spec 更新 + commit message 草稿寫 `./git_commit_msg`（不 commit，等批准）。
