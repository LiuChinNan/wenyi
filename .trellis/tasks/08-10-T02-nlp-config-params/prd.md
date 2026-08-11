# PRD — config.yaml 增加 nlp pipeline 參數

> 父任務：`08-11-prepare-nlp-loop`（meta）。本 task 是 prepare-nlp 命令族的**模型選擇
> 能力上游**：讓 NLP 解析（模型與功能）由 `config.yaml` 驅動，而非 `runner.py` 硬編碼
> `_MODELS`。sidecar 契約（[定]）由 T01 定型，本 task 只做**選擇/載入層**，不改 sidecar
> 結構。依賴：無前置（可與 T01 並行）；被 T06（prepare-nlp 命令）與 T04（EOS 句界）消費。

## Goal

在 `config.yaml` 增加 `nlp:` 區段，讓 prepare 管線的 NLP 解析（模型與功能）可由配置驅動，而非 `runner.py` 硬編碼 `_MODELS`。目的不是引入新引擎，而是把「用哪個模型、開不開 EOS」從程式碼提升到使用者可見的配置層——無 NLP 背景的使用者改 YAML 即可換模型變體，不必碰程式碼。

## Background（證據）

- `runner.py:20-22` 硬編碼：`zh=CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_SMALL_ZH`、`ja=NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA`。載入點 runner.py:89 `hanlp.load(_MODELS[self.source_lang])`（lazy + `_PIPE_CACHE` 進程內單例）；模型名稱查詢/校驗 runner.py:54,63,71。
- HanLP MTL 候選（`mtl.html`）：
  - zh: `CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_SMALL_ZH`（現用）/ `_BASE_ZH`；`OPEN_*` 變體；`CLOSE_*_UDEP_SDP_CON_ELECTRA_SMALL_ZH`
  - ja: `NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA`（現用，zip 實含 ner/dep/con/srl）
  - 多語（含 zh+ja，可單模型取代雙模型）: `UD_ONTONOTES_TOK_POS_LEM_FEA_NER_SRL_DEP_SDP_CON_MMINILMV2L6` / `_L12` / `XLMR_BASE`（130 語）
- EOS/句分割（`eos.html`）：zh `UD_CTB_EOS_MUL`；ja TBD（供 T04 消費）。
- **注意（T01 落地後契約關係）**：sidecar `analyzer_id` 就是實際用的 HanLP 模型註冊名（runner.py `analyzer_id` property）——模型切換後，`source_digest` 不變但 `analyzer_id` 變 → 舊 nlp 檔被 `nlp_chapter_is_valid`（runstore.py:304-340）判為無效重跑。**本 task 的模型覆寫因此自動獲得「模型換了會重標註」的正確語意，無需額外 stale 邏輯。**

## Requirements

1. `config.yaml` 新增 `nlp:` 區段，至少含：
   - `token_mtl: [auto|yes|no]` — 是否用 MTL tok/pos/ner 模型（auto=依語言選預設）
   - `token_eos: [auto|yes|no]` — 是否用 EOS/句分割模型
   - 可擴充：模型覆寫（如 `models: {zh: ..., ja: ...}`）以選 BASE/OPEN/多語變體
2. runner 讀 config 決定模型與功能；`auto` 走現有預設，`no` 停用對應解析。
3. 模型名稱校驗：未知模型名稱報明確錯誤（不靜默 fallback）。
4. 與 `pyproject` `nlp` extra 依賴一致（hanlp/transformers/torch）。

## Acceptance Criteria

- [ ] config 無 `nlp:` 時行為等同現狀（auto 預設；現有 6 個 nlp 測試不破）。
- [ ] `token_mtl: no` → 不載 MTL，無 tok/pos/ner 注入。
- [ ] `token_eos: yes` + 配置 EOS 模型 → 啟用句分割（供 `nlp-sentence-split` 使用）。
- [ ] 模型覆寫生效（如選 BASE 變體 / 多語模型），且 `analyzer_id` 正確記錄實際模型名（sidecar 校驗鏈不破）。
- [ ] 未知模型名稱 → 明確錯誤（非靜默）。
- [ ] 全套件測試綠。

## 依賴 / 關係

- 父任務：`08-11-prepare-nlp-loop`（meta）。被消費：T06（prepare-nlp 命令讀 `nlp:` 區段決定模型/開關）、T04（EOS 句界，消費 `token_eos` + EOS 模型選擇）。
- 上游：無（獨立可先行）。
- 不變更 sidecar 契約（那是 T01 [定]）、不變更 R-18 抽取邏輯（那是 `r18-*` 任務）。

## Deferred from r18-register-keep oracle review（2026-08-10, session `ora-1`）

- **P1b — `_MODELS` 硬編碼 → `NlpConfig`**：`runner.py:19-22,64,77` 把語言/模型/HanLP 註冊名耦合。本 task 移入 `NlpConfig`（Pydantic 驗證的語言→模型映射），**保留單張映射表，不造 provider hierarchy**（與「不引進新引擎」約束一致）。
- **C3 — Torch/CUDA 供應鏈 + 授權治理**：`torch>=2.0` 解析到 2.13，Linux lock 含 CUDA/NVIDIA/Triton 大型依賴；zh/ja 模型為 CC BY-NC-SA（商用排除）。本 task 明確 CPU/GPU 安裝策略、模型來源、授權模式。
- 來源：`ora-1 / ses_0141ffbceffea8NLYkaHmZNSDI`。

## Out of Scope

- sidecar 契約改動（T01 所有權）
- 新 NLP 引擎 / 模型訓練微調
- HanLP dictionary 注入（T03/T06 所有權；本 task 只選模型）
