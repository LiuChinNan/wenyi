# Implement — Glossary IDIOM + FOREIGN_LANG原字

## Checklist（串行，單 agent）

1. store.py：白名單加 `IDIOM` + FOREIGN_LANG 硬閘（缺 `原語:` → `ValueError(missing_orig_spelling)`）
   - 驗：`uv run pytest tests/test_glossary.py -q`
2. prompts.py：`_TERM_TYPE_GUIDE` 加 IDIOM 條 + FOREIGN_LANG 原字例句 + 優先序（IDIOM>FOREIGN_LANG）+ IDIOM 豁免收錄
   - 驗：`uv run ruff check trans_novel/agents/prompts.py`
3. 回填樣本 term.json：ch2 2 筆補原語；ch11 あばたもえくぼ→IDIOM/lyric；ch15 快楽の電気椅子→IDIOM/metaphor（走 manual/review 路徑）
   - 驗：樣本章 `render_glossary` 不斷；`rg '原語:' state/.../term.json`
4. 補測試：IDIOM 歸一保留；FOREIGN_LANG 無原語拒收；有原語放行；旧 DB 缺欄相容不炸
   - 驗：`uv run pytest tests/test_glossary.py tests/test_glossary_agents.py -q`
5. 全量驗：`uv run ruff check .` + `uv run pytest -q`

## 風險檔 / 回滾點

- `trans_novel/glossary/store.py`（白名單+硬閘；回滾先改回填再 revert 程式）
- `trans_novel/agents/prompts.py`（E501 豁免中文 prompt；改前後 prompt 迴歸測 byte-identical 注意）
- `state/.../term.json` 樣本（只動 ch2/11/15 目標條目，不順手改他條）

## 不做

- DB 新欄位、整句入庫、全書回填、召回閾值重調、prompt 單元測試新檔（既有迴歸守衛即可）
