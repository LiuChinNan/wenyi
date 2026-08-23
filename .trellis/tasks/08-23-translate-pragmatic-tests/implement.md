# Implement: 37 條翻譯原則逐條單元測試

## Checklist

### Phase 1: 寫測試檔案
- [ ] 寫 `tests/test_translate_pragmatic.py`
  - 37 條 prompt coverage tests（離線，驗證 `prompts.py` 包含對應關鍵詞）
  - 37 條 effectiveness tests（real LLM, temp=0.0，驗證實際翻譯正確）
- [ ] 每條測試：完整日文段落（3-5 句）、must_contain / must_not_contain 斷言
- [ ] 每個測試 method docstring 標註 tag 對應 `prompts.py` 區塊

### Phase 2: 驗證
- [ ] `pytest tests/test_translate_pragmatic.py -v` — 離線 coverage tests 全部通過
- [ ] 有 API key：`pytest tests/test_translate_pragmatic.py -v` — effectiveness tests 全部通過
- [ ] 無 API key：effectiveness tests 全部 skip，不影響 CI

### Phase 3: 檢查
- [ ] ruff lint 通過
- [ ] 確認測試實際使用 repo 中的 `prompts.py`（非獨立 prompt 字串）
