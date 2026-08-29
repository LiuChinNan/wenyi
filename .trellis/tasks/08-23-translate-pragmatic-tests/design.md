# Design: 37 條翻譯原則逐條單元測試

## 目標

驗證 `agents/prompts.py` 中 `PRAGMATIC_FAITHFULNESS` + `JA_PRAGMATIC` 所定義的 37 條語用翻譯原則，在實際 LLM 翻譯中確實生效。

## 測試策略

### 雙層測試

**Layer 1 — Prompt Coverage（離線）**: 驗證 `prompts.py` 中的 `PRAGMATIC_FAITHFULNESS` + `JA_PRAGMATIC` 文字確實包含每條原則對應的關鍵字/關鍵概念。不依賴 LLM，CI 可跑。

**Layer 2 — Pragmatic Effectiveness（real LLM）**: 用真實 LLM（temp=0.0）驗證完整 prompt 能引導 LLM 在實際段落翻譯中保留該語用效果。API key 缺時 skip。

### 測試粒度
37 條逐條展開（對應用戶提供的原文原則），tag 回 `prompts.py` 對應區塊（`PRAGMATIC_FAITHFULNESS` 或 `JA_PRAGMATIC`）。

### 驗證方法
每條測試 = 三段式斷言：
1. **Input**: 含足夠上下文的日文段落（3-5 句，讓原則能生效）
2. **MustContain**: 譯文應出現的關鍵詞/短句（證明原則生效）
3. **MustNotContain**: 譯文不應出現的關鍵詞（證明常見錯誤被避免）

### 溫度設定
temp=0.0（透過 tier options 設定），確保輸出穩定可重現。

### 跳過機制
`@unittest.skipif(no_api_key)` — 無 API key 時自動跳過，不影響 CI。

## 檔案結構

```
tests/
  test_translate_pragmatic.py  # 37 條 prompt coverage（離線） + 37 條 effectiveness（real LLM）
```

## 測試類別映射

| 類別 | 原則編號 | 測試數 |
|------|----------|--------|
| 句法結構 | 1, 2, 28, 29 | 4 |
| 文字遊戲 | 3, 4, 5, 6, 12, 13 | 6 |
| 慣用語 | 7, 8 | 2 |
| 雙層語義 | 9, 10, 11 | 3 |
| 語義/指涉 | 14, 15, 17 | 3 |
| 語用/委婉 | 16, 18, 23, 24 | 4 |
| 人物聲音 | 19, 20, 21, 22 | 4 |
| 語境判斷 | 25, 26 | 2 |
| 誤導/延遲 | 27 | 1 |
| 文化/外來語 | 32, 33, 34 | 3 |
| 方言 | 30, 31 | 2 |
| Translation Loss | 37 | 1 |

## 不做的

- 不做參數化測試模板（每條手寫，可讀性優先）
- 不做跨語言測試（僅 ja → zh_TW）
- 不做 CI regression 整合
- 不做 fuzzy string matching（用 keyword assertion，簡單可靠）
