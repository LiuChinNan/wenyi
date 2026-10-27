# R4 seg55 引號漏失階段排查

**結論：語料不足以定位 translate / polish / review-fix / postprocess 中的第一個消失階段。** 可重現證據只證明不同歷史 state 快照的落盤 target 字形不同；現有 `llm_prompts.jsonl`/`llm_pairs_*.jsonl` 沒有可把同一 seg 的原始 translate 回應、polish 回應、review-fix replacement 與 postprocess 前後值串成完整鏈的紀錄。`postprocess/punct.py:37` 確實會把 `「」` 轉成 `“”`，因此能解釋「看起來沒有正典引號」，但不能僅由現有歷史檔案證明它是 seg55 起群體變化的第一個原因。

- **Query**: 定位 seg55 起引號在哪一處理階段消失。
- **Scope**: internal
- **Date**: 2026-10-27

## 證據方法

以同一書、同一章 `ch2.json` 的 seg 50/54/55/58/66 做跨歷史快照比對；選 seg50、54、55 作為漏正典「」反例，seg66 作為正常「」反例，另以 seg58 的 `“”` 作為非刪除而是字形轉換反例。JSON 每段的 line 由 `grep -n '"index": N'` 實測取得。

## 階段 × 引號存在證據表

| 階段/檔案 | seg50 | seg54 | seg55 | seg58 | seg66 | 證據 |
|---|---|---|---|---|---|---|
| v6_bad chapter snapshot | 正典「」 | 無 | 無 | 無 | 無 | `...All.v6_bad/chapters/ch2.json:706`（seg50）；`:762`（seg54）；`:776`（seg55）；`:818`（seg58）；`:930`（seg66）。實際 JSON target：seg50=`「原來根本撐不過去呢」`，seg54/55/58/66 無 `「」`。 |
| v10_bad chapter snapshot | `“”` | 無 | 無 | `“”` | 無 | `...All.v10_bad/chapters/ch2.json:606`、`:654`、`:666`、`:702`、`:798`。實際 target：seg50=`“根本跨不過去嘛”`；seg54/55 無引號；seg58 含 `“咕啾”`；seg66 無。 |
| good_v13 chapter snapshot | `“”` | 無 | 無 | `“”` | 無 | `...All.good_v13/chapters/ch2.json:606`、`:654`、`:666`、`:702`、`:798`。target seg50=`“根本撐不過去嘛。”`；seg54/55 無；seg58 含 `“啾”`；seg66 無。 |
| before_speech_cleanup chapter snapshot | `“”` | 無 | 無 | 無 | 無 | `state/...All.before_speech_cleanup/chapters/ch2.json`；target seg50=`“哪有什么能跨越的道理啦”`，seg54/55 無。 |

以上是歷史快照差異，不是同一次執行的即時 pipeline trace。

## 具體漏/正常段與原始 LLM 回應檢查

### 漏失段

- **seg50**：日文 source `「乗り越えられるわけがなかったね」`；v6_bad target 在 `.../chapters/ch2.json:706-711` 為 `「原來根本撐不過去呢」`，v10_bad `:606-611` 為 `“根本跨不過去嘛”`，good_v13 `:606-611` 為 `“根本撐不過去嘛。”`。
- **seg54/55**：v10_bad `:654-677` 及 good_v13 `:654-677` target 均為普通敘述、沒有 `「」`；seg55 source 是列舉/敘述，不是對話，故不能單憑缺引號判定漏失。
- **seg58**：v10_bad `:702-717` target 含 `“咕啾”`；good_v13 同段 `:702-717` 含 `“啾”`。這是彎引號存在，反證「正典字形消失」不等於引號字符被刪除。

### 正常/反例段

- **seg50 v6_bad** 保留 `「」`（上表與 `:706-711`）。
- **seg66** 各快照是敘述句，沒有對話引號；不可作「正常對話」樣本。
- `state/...All.v6_bad/chapters/ch3.json` 的 seg66（grep 實測 `"index": 66` 附近）target 為 `「為了不太被別人看見，在教室或社團室大樓吃飯的傢伙也變多了」`，是同書同版本的正典引號反例；同時證明落盤資料存在 `「」`。

## 原始 prompt/response 證據限制

- `state/...All.good_v13/llm_prompts.jsonl:125`（grep 實測）包含翻譯 system prompt 與該章上下文，但單行是 prompt log，不是可按 seg 編號抽出的 translate response 快照。
- `state/...All.good_v13/merged/llm_pairs_001.jsonl:1` 含 source `乗り越えられるわけがなかったね`，但 response 是 chapter analysis JSON（欄位 characters/terms 等），不是該段翻譯回應；因此不能當 translate 階段輸出證據。
- `state/...All.good_v13/merged/llm_pairs_128.jsonl:1` 同樣命中 source，但 response 是 terms JSON；不能當 polish 或 review-fix replacement 證據。
- `find state -type f` 實測找到大量 `reviews/.../patch-history.json`、`rounds/.../fixers/*.json` 與 `llm_pairs_*.jsonl`；未找到名為 `translation_history` 的檔案。`chapters/*.json` 只存最終/某版本 segment 的 `target`、`polished`、`meta`，沒有 translate_raw、polish_raw、review_fix_raw、postprocess_before 欄位。

## postprocess 嫌疑核對

`trans_novel/postprocess/punct.py:29-37` `_convert_quotes()` 明確執行：

```python
text = text.translate(str.maketrans({"「": "“", "」": "”", "『": "‘", "』": "’"}))
```

所以實測語義是 **正典引號轉彎引號**，不是刪除。v10_bad/good_v13 `ch2.json` seg50 與 seg58 的 `“”`（file:line 見上表）證實落盤結果確實有 `“”`，可見轉換產物；沒有證據顯示該函式令字符長度歸零。其 docstring/模組說明也在 `punct.py:1-7,35-37` 將此行為列為既定規則。

## 未驗證

- **[INFERRED]** seg55 起的大範圍差異可能與某次翻譯/潤色批次或 postprocess 規則版本切換相關；目前沒有同一 seg 的階段快照，不能定案。
- **[INFERRED]** review-fix 可能改變單段引號；現有 `reviews/.../fixers/*.json` 可作後續查證，但本次樣本未形成完整前後鏈，故不作指控。
- **[INFERRED]** `「」→“”` 會讓人工檢查誤判「沒有引號」；已由 v10_bad/good_v13 中 `“”` 實證存在，但尚未證明它造成 seg55 起的批次邊界。

## 建議下一步（依據：目前證據缺口）

重新執行一個包含 seg50、55、58、66 的最小批次，逐階段保存：translate raw response、polish raw response、review-fix replacement、postprocess 前/後 target；每列以 seg index 與引號集合（`「」『』“”‘’`）記錄。只有這種同批鏈才能定位第一個變化階段。
