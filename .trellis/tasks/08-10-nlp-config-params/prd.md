# PRD — config.yaml 增加 nlp pipeline 參數

## Goal
在 `config.yaml` 增加 `nlp:` 區段，讓 prepare 管線的 NLP 解析（模型與功能）可由配置驅動，而非 `runner.py` 硬編碼 `_MODELS`。

## Background（證據）
- `runner.py:19-22` 硬編碼：`zh=CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_SMALL_ZH`、`ja=NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA`。
- HanLP MTL 候選（`mtl.html`）：
  - zh: `CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_SMALL_ZH`（現用）/ `_BASE_ZH`；`OPEN_*` 變體；`CLOSE_*_UDEP_SDP_CON_ELECTRA_SMALL_ZH`
  - ja: `NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA`（現用，zip 實含 ner/dep/con/srl）
  - 多語（含 zh+ja，可單模型取代雙模型）: `UD_ONTONOTES_TOK_POS_LEM_FEA_NER_SRL_DEP_SDP_CON_MMINILMV2L6` / `_L12` / `XLMR_BASE`（130 語）
- EOS/句分割（`eos.html`）：zh `UD_CTB_EOS_MUL`；ja TBD。

## Requirements
1. `config.yaml` 新增 `nlp:` 區段，至少含：
   - `token_mtl: [auto|yes|no]` — 是否用 MTL tok/pos/ner 模型（auto=依語言選預設）
   - `token_eos: [auto|yes|no]` — 是否用 EOS/句分割模型
   - 可擴充：模型覆寫（如 `models: {zh: ..., ja: ...}`）以選 BASE/OPEN/多語變體
2. runner 讀 config 決定模型與功能；`auto` 走現有預設，`no` 停用對應解析。
3. 模型名稱校驗：未知模型名稱報明確錯誤。
4. 與 `pyproject` `nlp` extra 依賴一致（hanlp/transformers/torch）。

## Acceptance Criteria
- [ ] config 無 `nlp:` 時行為等同現狀（auto 預設）。
- [ ] `token_mtl: no` → 不載 MTL，無 tok/pos/ner 注入。
- [ ] `token_eos: yes` + 配置 EOS 模型 → 啟用句分割（供 `nlp-sentence-split` 使用）。
- [ ] 模型覆寫生效（如選 BASE 變體 / 多語模型）。
- [ ] 未知模型名稱 → 明確錯誤（非靜默）。
- [ ] 全套件測試綠。

## 依賴 / 關係
- `nlp-sentence-split` 依賴本任務提供 EOS 模型選擇。
- 不變更 R-18 抽取邏輯（那是 `r18-*` 任務）。

## Deferred from r18-register-keep oracle review（2026-08-10, session `ora-1`）
- **P1b — `_MODELS` 硬編碼 → `NlpConfig`**：`runner.py:19-22,64,77` 把語言/模型/HanLP 註冊名耦合。本 task 移入 `NlpConfig`（Pydantic 驗證的語言→模型映射），保留單張映射表，不造 provider hierarchy。
- **C3 — Torch/CUDA 供應鏈 + 授權治理**：`torch>=2.0` 解析到 2.13，Linux lock 含 CUDA/NVIDIA/Triton 大型依賴；zh/ja 模型為 CC BY-NC-SA（商用排除）。本 task 明確 CPU/GPU 安裝策略、模型來源、授權模式。
- 來源：`ora-1 / ses_0141ffbceffea8NLYkaHmZNSDI`。
