# Implement — strata provider migration

驗證指令一律以 repo 根為工作目錄。真機步驟需 `export STRATA_API_KEY=...`
（不寫入任何檔案）。

## 1. Provider 模組（TDD 先行）

- [ ] 1.1 先寫失敗測試（`tests/test_llm.py` 或新 `tests/test_llm_strata.py`）：
  - `build_client(_config("strata"))` 回 `StrataClient`
  - 預設 `base_url == "http://localhost:18001/v1"`
  - `api_key_env == "STRATA_API_KEY"`、`requires_api_key is True`
  - `supports_json_schema is True`
  - 空環境下 `validate_credentials()` 拋 `RuntimeError` 且訊息含 `STRATA_API_KEY`
  - 有 key 時 `validate_credentials()` 不拋
  - **驗證**：`uv run pytest tests/test_llm_strata.py -q` → 預期紅（模組不存在）
- [ ] 1.2 新增 `trans_novel/llm/providers/strata.py`（薄子類，見 design.md 契約表）
- [ ] 1.3 `trans_novel/llm/factory.py` 加 `strata` 分支，並更新未知 provider 錯誤訊息字串
- [ ] 1.4 **驗證**：`uv run pytest tests/test_llm_strata.py -q` → 全綠；
  `uv run ruff check trans_novel/ tests/`

## 2. reasoning 檔位真機驗證

- [ ] 2.1 以 `StrataClient` 直調，比對頂層 `reasoning_effort` low vs high：
  reasoning 字元數需有明顯差異（先前實測 low≈14、high≈100+）
- [ ] 2.2 確認 thinking=False 時 `reasoning_effort="none"` 真的回 0 reasoning、
  `content` 非 null
- [ ] 2.3 **驗證**：輸出數字入 PRD；若 low/high 無差異則回 Plan 改設計
  （不可假裝成功）

## 3. config.yaml 遷移

- [ ] 3.1 改 `provider: strata`、`base_url: http://localhost:18001/v1`、
  `api_key_env: STRATA_API_KEY`、`reasoning_style: openai`
- [ ] 3.2 三個 tier 的 `model` 改 `SC117-Qwen3.8-Flash-Next-IQ3_S`
- [ ] 3.3 `max_tokens` 由 100000 下修至 4096（ctx 8192）；註解寫明 ctx 上限來源
- [ ] 3.4 tier 思考檔位：strong=thinking/medium、cheap=thinking/low、
  fast=thinking false
- [ ] 3.5 **驗證**：`uv run python -c "from trans_novel.config import Config; c=Config.load('config.yaml'); print(c.llm.provider, c.llm.reasoning_style, c.llm.tiers['fast'].options)"`

## 4. 長文容量驗證（對應最高風險）

- [ ] 4.1 以 `max_chars_per_batch: 1800` 造一段接近實務的長文＋glossary 注入，
  真機呼叫，確認 `content` 非 null
- [ ] 4.2 若超限：依序下修 `segment.max_chars_per_batch`、
  `pipeline.rolling_context_segments`，重測至穩定；記錄最終值於 PRD
- [ ] 4.3 **驗證**：真機呼叫 `content` 非空、`finish_reason == "stop"`

## 5. 金鑰與回歸

- [ ] 5.1 `git grep -n "sk-strata" -- . ':!*.md'` → 必須為空
- [ ] 5.2 `uv run pytest tests/ -m "not slow" -q` → 全綠
- [ ] 5.3 既有 zh_TW smoke 改走新 provider 或保持可跑（若改，需維持 19 案語意）

## Review Gates

- Gate A（步驟 1 後）：provider 契約測試全綠才動 config。
- Gate B（步驟 2 後）：reasoning 分級有實測數字才動 tier 檔位。
- Gate C（步驟 5 後）：全 suite 綠＋無明文金鑰，才進入 commit。

## Rollback Points

- 每次 commit 前留 `config.yaml` 原值（`git diff` 可還原）。
- 真機驗證失敗時只改 yaml 回 vLLM，不需 revert 程式碼。
