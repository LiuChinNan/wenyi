# 執行計畫：FOREIGN_LANG 外國語抽取類型

## 有序步驟

1. **store.py 白名單**（SSOT）：`TERM_TYPE_PRIMARY_ORDER` 加 `FOREIGN_LANG`；`TERM_TYPE_PRIMARY_SET` 自動派生（`frozenset(TERM_TYPE_PRIMARY_ORDER)`）。
2. **prompts.py `_TERM_TYPE_GUIDE`**：加 `FOREIGN_LANG` 行（語義 + 例詞：外語在源文直出或片假名轉寫，標明原文語言與原字）。
3. **prompts.py `GLOSSARY_EXTRACTOR_SYSTEM`**：加「外國語」抽取段（第 4 類），含收錄門檻 + target 掛 `$aging`/`$gene` 書級 scope + note 標原文語言/原字；指令文本放 JSON 示例 `}` 之後；JSON 示例用具體例值。
4. **prompts.py `render()`**：加 `kwargs.setdefault("aging", "")`、`kwargs.setdefault("gene", "")`（預設空串，向後兼容）。
5. **驗證**：
   - `ruff check trans_novel/ tests/`
   - `uv run pytest tests/ -k glossary`
   - `uv run pytest tests/test_term_type_guide.py`（防漂移）
   - 渲染冒煙：`render("glossary_extractor_system", src="ja")` 斷言無裸 `$aging`/`$gene`/`$src_label` 殘留。
6.（可選）對該書 state 重跑 extractor，確認外國語條目歸類為 `FOREIGN_LANG`。

## 回滾點

- 每步可獨立回滾；store.py 與 prompts.py 改動互為一體（白名單 + prompt），回滾 = git 還原兩檔。
- 已入庫 `FOREIGN_LANG` 條目回滾後由 `_normalize_term_type` 歸一回 `TERM`，不炸庫。

## 驗收命令

```bash
uv run ruff check trans_novel/ tests/
uv run pytest tests/ -k glossary
uv run pytest tests/test_term_type_guide.py
```
