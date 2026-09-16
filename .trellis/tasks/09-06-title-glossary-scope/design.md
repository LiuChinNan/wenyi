# Title Scope 過濾 — 技術設計（pending，重啟入口）

狀態：pending（主上 0906 指示 pending 期間不再追問 Q1）。動工前需先解 P-Q1/P-Q2（見 `prd.md`）。

## 現狀（實測，不重議）

- 活路徑唯一：`trans_novel/pipeline/translation.py:895`
  `glossary_text = prompts.render_glossary(glossary.all_terms())`，全表直渲染；
  呼叫點 `translation.py:161`（全書譯完後，門控 `not pending_chapters`）。
- 死入口：`trans_novel/pipeline/understanding.py:851`（`_translate_titles:622` 全倉零調用者，
  僅 docstring 提及）。修或不修不影響運行，只影響復活風險。
- 分批：`translation.py:884-892`（≤40 條/4000 字一批）；實測單書 1 批 1035 行/44407 字。
- 最小解錨點：`translation.py:559-566` `chapter_term_snapshot`（`terms_in` 復用）；
  `glossary/store.py:1148-1168` `terms_in`（source/別名命中，跳 provisional，留 conflict）。

## 目標形狀

```python
def title_term_snapshot(glossary, titles: list[str]) -> list:
    terms = glossary.all_terms()          # P-Q2：或 terms_active()，重啟時定
    text = "\n".join(titles)              # titles only，不含 digests
    return GlossaryStore.terms_in(terms, text)
```

- `translation.py:895` 改為 `render_glossary(title_term_snapshot(glossary, titles))`。
  注意：`glossary_text` 現算於批循環外（`:895` 在 `for batch` 之前，全批共用全表）；
  過濾後須移入批循環內（每批按該批 titles 過濾），否則一批標題污染另一批。
- understanding 死入口：P-Q1=A 才同步同 helper；=B 則不動（行數零變化）。

## 邊界與契約

- 過濾鍵 = 待譯標題文本 only。digests（相鄰章摘要）不入鍵，防回灌膨脹。
- `provisional` 不注入（沿 `terms_in` 語義）；`conflict` 照常注入。
- 空命中：`render_glossary([])` 須先驗行為（動工首驗點，讀 `prompts.py:1255-1273`）。
- 行格式零動（dump-trim 終稿已鎖）；Translator/Reviewer/Polisher 章快照零動；
  無 prompt 專門單測（調度硬約束，既有 `pytest -k glossary` 守衛）。

## 驗收（重啟時連 prd 一併審）

- 標題請求零全表（全裸書 line 1847 場景 < 50 行量級，而非 1035）。
- 別名命中構造測：含已知 source/別名標題必注入該行。
- `pytest -k glossary` + ruff 綠；命中術語標題譯名抽查一致。

## 回滾

- 單函數 + 單呼叫點改動；回滾 = 還原兩行。風險低，無遷移。
