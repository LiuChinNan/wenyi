# Implement — glossary data-cleaning loop（dump 全域資產 → HanLP dict 注入）

> 對應 prd：`08-10-glossary-llm-loop/prd.md`；design：同目錄 `design.md`。
> 執行順序即下列清單；每步完成跑對應測試。

## 執行清單

1. **`trans_novel/glossary/dumper.py`**（新）
   - `dump_glossary_asset(store, lang, out_path, include_aliases=True) -> int`：
     讀全部條目 → 過濾 `status != 'conflict'` → 組 `{source: None, *aliases: None}` →
     原子寫 JSON（`write_json_atomic`，runstore.py:61-67 慣例）。
   - `merge_asset(existing: dict, new: dict) -> dict`：併集，key 去重。
   - `_SOURCE_ONLY_TYPES`（称谓/敬称/口癖/固定表达）只 source（store.py:30 規則）；
     其它類型 source+aliases 皆入。
   - 單元測試（新 `tests/test_glossary_dump.py`，tempdir + 真實 store）：
     - 格式：`{"肉棒": null, ...}`，非 conflict 才入；
     - conflict 條目被排除；
     - `_SOURCE_ONLY_TYPES` 的 aliases 不入；
     - `merge_asset` 併集去重；
     - 空庫 → 空 dict 仍落盤。

2. **`trans_novel/nlp/runner.py` 變更（C 通道）**
   - `HanLPRunner.__init__(source_lang, dictionary: dict[str, str | None] | None = None)`。
   - `_ensure_pipe()`：`hanlp.load(_MODELS[lang], dictionary=self._dictionary)`（runner.py:77）；
     dictionary None → 不傳參數（現行為）。
   - 注意：`_PIPE_CACHE` key 需含 dictionary 身份——不同字典不得共用同一 pipe
     （key 改 `(lang, id(dict))` 或字典內容 hash；簡潔做法：`(lang, tuple(sorted(dict)))`）。
   - 驗證：`uv run pytest tests/test_nlp.py -q`（既有 mock pipe 測試不破）。

3. **`trans_novel/pipeline/orchestrator.py` 變更（最小）**
   - `prepare(nlp=True)` 建 runner 處：讀 `assets/glossary/{lang}.json`
     （存在才傳 dictionary；不存在 → None 退化）。
   - 資產路徑：repo 根 `assets/glossary/`（全域資產慣例），或 config 可覆蓋（若已有 paths 慣例）。
   - 驗證：`uv run pytest tests/test_cli.py tests/test_nlp.py -q`。

4. **`trans_novel/cli.py` — `glossary dump` 子命令**
   - `glossary dump --book <書> [--lang zh|ja] [--out <路徑>] [--no-aliases] [--dry-run]`。
   - 流程：開 RunStore/GlossaryStore → dump → 已存在資產 merge → 原子覆寫。
   - 預設 out：`assets/glossary/{lang}.json`。
   - 測試：`tests/test_cli.py` 加 dump 路徑（tempdir + 樣本書）。

5. **`tests/test_nlp_real.py` 擴充（真實端到端 gate）**
   - 新測試：`dictionary={'肉棒': None}` 注入 → 真實句「她摸着他的肉棒」
     tok 直接含 肉棒（對照：無字典時拆散）。
   - ja 同法：`dictionary={'クリトリス': 'N'}` → 命中。
   - 驗證：`uv run pytest tests/test_nlp_real.py -q` 全綠（現有 6 + 新增）。

## 驗收命令

```bash
uv run pytest tests/ -q                                    # 全套件（479 現有 + 新增）
uv run pytest tests/test_nlp_real.py -q                    # 真實 NLP gate（含注入命中）
uv run pytest tests/test_glossary_dump.py tests/test_nlp.py -q
uv run ruff check trans_novel/glossary/dumper.py trans_novel/nlp/runner.py trans_novel/cli.py trans_novel/pipeline/orchestrator.py
```

## Review Gates

- 每步完成跑對應測試（上列清單內嵌）。
- 步驟 4 完成後：`trellis-check` 審跨層（runner/orchestrator/cli/store）。
- 步驟 5 完成後：全套件綠才算完成；真實注入 gate 失敗 → 回步驟 2 修 runner。

## Rollback

- 步驟 1-4 失敗：只動新 dumper + runner 參數 + CLI，dictionary=None 即恢復現行為。
- 步驟 5 失敗：不提交；修至綠。
- 全程無 DB schema 變更、無 migrate、無破壞性操作。