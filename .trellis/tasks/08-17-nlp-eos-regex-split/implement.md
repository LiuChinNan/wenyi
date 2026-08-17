# Implement — 句子切分器：EOS 模型與 repo SENT_SPLIT 分流

## 執行清單

1. **`trans_novel/nlp/runner.py`**
   - import：`from ..ingest.segmenter import _SENT_SPLIT`
   - 新增 `_uses_eos_model()` 方法（D2 判定，單一 SSOT）：
     - `token_eos == "no"` → False
     - `token_eos == "yes"` → True
     - `token_eos == "auto"` → `self.source_lang != "ja"`
     - `nlp_config is None` → False
   - `eos_enabled` property → 委託 `_uses_eos_model()`（docstring 更新語意）
   - `_eos_model_name_for(lang, nlp_config)`：`token_eos == "no"` 或（`auto` 且 `lang == "ja"`）→ None；其餘回傳模型名（白名單校驗保留）
   - `_sentence_projection`：雙路徑
     - `_uses_eos_model()` True → 現況 HanLP 路徑**原樣保留**（`\u3000` 保護 + 保真守則）
     - False → `{"sentences": [s for s in _SENT_SPLIT.split(source) if s]}`（空段 → `{}`）
   - `run_document`：跳過判斷前補查——`not self._uses_eos_model()` 且 sidecar 有效但任一段缺 `sentences` → 不跳過（重標補）；EOS 模型模式不加此條件（降級語意保留）
2. **`trans_novel/config.py`**：`token_eos` docstring 更新三態分流表（auto: ja→regex、zh/en→EOS 模型；yes→EOS 模型；no→regex）
3. **`config.yaml`**：`token_eos` 註解更新（同上）
4. **`tests/test_nlp.py`**
   - 既有 yes 語意測試保留（行為不變）
   - 新增：auto+ja → `eos_enabled` False、`_eos_model_name_for("ja", cfg)` None、`_sentence_projection` 用 regex（join == source）
   - 新增：auto+zh → `eos_enabled` True、`_eos_model_name_for("zh", cfg)` == "UD_CTB_EOS_MUL"
   - 新增 regex 保真測試：`\u3000` 保留、`…` 句界、無標點長句單句、尾空串過濾、空段 `{}`
   - 新增 D4 測試：regex 模式 sidecar 缺 sentences → 重標；EOS 模式缺 sentences → 不觸發 D4
5. **`tests/test_nlp_digest.py`**：檢查既有測試（analyzer_id eos 段語意）——yes 不變；如測 auto+ja 則預期無 eos 段
6. **`tests/test_config.py`**：不動（欄位保留）

## 驗證指令

```bash
uv run pytest tests/test_nlp.py tests/test_nlp_digest.py tests/test_config.py -x -q
uv run pytest -x -q
ruff check trans_novel/nlp/runner.py trans_novel/config.py
```

## 實測驗證（真書 ja，auto 模式）

```bash
uv run trans-novel prepare-nlp "<書路徑>"   # 確認 sentences 產出
python3 /tmp/split_quality_regex.py          # join(sentences)==source 100% + analyzer_id 無 eos 段
```

注意：真書重跑會觸發 MTL 重標（D4），耗時。若主上不想重跑真書，可只跑單元測試 + 用現有 sidecar 模擬驗證。

## Review Gate

- 實作完成 → 跑驗證 → 回報主上，確認後進 Phase 3（spec update + commit）。

## 回滾點

- 改動集中在 runner.py + config docstring + 測試；git checkout 可完整回滾（無 schema/data 遷移）。