# Design — glossary data-cleaning loop（人工 refine → dump 全域資產 → HanLP dict）

> 對應 prd：`08-10-glossary-llm-loop/prd.md`。主上 2026-08-10 定調：
> 這是資料清理循環（data cleaning loop）——**人工是審核者**，glossary.db 是清理成果，
> dump 資產是機器出口，HanLP dict 注入讓成果反哺斷詞。C 通道為核心（spike 證實），
> 無 LLM 批量審核 agent。

## 1. 閉環資料流

```
┌─────────────────────────────────────────────────────────────┐
│ 人工 refine（既有 glossary refine / resolve，逐詞確認）      │
│   glossary.db ←── upsert（conflict 保護 seed 固定值）        │
└──────────────────────────┬──────────────────────────────────┘
                           │
                           ▼
              glossary dump --book <書>          ← 新命令
                   │  source+aliases（status 正常者）
                   ▼
        assets/glossary/{lang}.json  ← 全域資產（跨書共用，按語言合併）
                   │
                   ▼
   prepare --nlp → HanLPRunner → hanlp.load(model, dictionary=資產)
                   │  tok 直接命中（肉棒不再拆散）
                   ▼
        nlp JSON 聚合（候選更乾淨）→ 人工再 refine → 循環
```

收斂：人工判斷「新候選增量低於閾值」即停（不自動化收斂判定）。

## 2. 資產格式（D2）

`assets/glossary/{lang}.json`：
```json
{
  "肉棒": null,
  "クリトリス": null,
  "チ×ポ": null
}
```
- key = source + aliases（`_SOURCE_ONLY_TYPES` 規則：稱謂/敬稱/口癖/固定表達只 source，
  其它類型 source+aliases 皆入）；value 恆 null（spike 驗證可行，POS 由模型自判）。
- 按語言分檔：zh.json / ja.json；多書同語言 dump → 併集，無重複。
- 只含 `status` 正常（非 conflict）條目；conflict 條目留待人工 resolve 後才入資產。

## 3. 新模組 / 變更

### 3.1 `trans_novel/glossary/dumper.py`（新）

- `dump_glossary_asset(store, lang, out_path, include_aliases=True) -> int`：
  讀 store 全部條目 → 過濾 `lang`（依 source 語言判定，或 CLI 指定）→ 過濾 conflict →
  組 `{source: None, *aliases: None}` → 原子寫 JSON（`write_json_atomic` 慣例）。
- 多書合併：`merge_asset(existing: dict, new: dict) -> dict`（併集，key 去重）。
- 回傳寫入條目數（供 CLI 顯示）。

### 3.2 `trans_novel/nlp/runner.py` 變更（C 通道）

- `HanLPRunner.__init__(source_lang, dictionary: dict[str, str | None] | None = None)`：
  `_ensure_pipe()` 時 `hanlp.load(_MODELS[lang], dictionary=dict)`（runner.py:77 改）。
- **hanlp.load 簽名（實測）**：`(save_dir, verbose, **kwargs)`——dictionary 走 kwargs，
  **value 可為 None**（不需 POS 標籤），zh/ja 兩模型皆實測有效（2026-08-10 spike）。
- **`_PIPE_CACHE` 身份陷阱**：不同 dictionary 不得共用同一 pipe——cache key 需含 dictionary
  身份（`(lang, tuple(sorted(dict)))` 或等效），否則「有字典」與「無字典」二情境互相污染。
- 載入來源：`prepare --nlp` 由 orchestrator 讀 `assets/glossary/{lang}.json` 傳入；
  dictionary 為 None → 現行為（零成本退化，現 6 個真實測試不破）。
- 資產檔快取：進程內單例（仿 `_PIPE_CACHE`），避免每章重讀 JSON。

### 3.3 `trans_novel/cli.py` 變更（`glossary dump`）

- `glossary dump --book <書> [--lang zh|ja] [--out <路徑>] [--no-aliases] [--dry-run]`：
  - `--lang` 省略 → 依該書 source_lang 判定（讀 manifest/nlp JSON）。
  - `--out` 省略 → `assets/glossary/{lang}.json`（repo 根，全域資產慣例）。
  - 已存在資產 → 併集後覆寫（原子寫）。
  - `--dry-run` → 只印將寫入條目，不落盤。
- 沿用 glossary_app 既有結構（cli.py:103）。

### 3.4 `trans_novel/pipeline/orchestrator.py` 變更（最小）

- `prepare(nlp=True)` 路徑：建 runner 時載入 `assets/glossary/{lang}.json`
  （存在才傳 dictionary）。orchestrator.py 現 `HanLPRunner(lang)` 呼叫點改參數。

## 4. 不變的契約

| 契約 | 驗證 |
|---|---|
| glossary.db 是 SSOT | dump 唯讀匯出，不寫回 store |
| seed 固定值不被覆寫 | upsert conflict 機制（store.py:322-329）不動 |
| 真實端到端 gate | `tests/test_nlp_real.py` 擴充：資產含 肉棒 → 真實句 tok 直接命中 |
| 無資產退化 | dictionary=None → 現 6 測試不破 |
| matcher identity | 資產 key 與 store matcher 同正規化（NFKC+casefold）|

## 5. 檔案變更清單

| 檔案 | 動作 |
|---|---|
| `trans_novel/glossary/dumper.py` | 新增（dump_glossary_asset / merge_asset）|
| `trans_novel/nlp/runner.py` | `__init__` 加 dictionary 參數；`_ensure_pipe` 傳 hanlp.load |
| `trans_novel/cli.py` | glossary_app 掛 `dump` 子命令 |
| `trans_novel/pipeline/orchestrator.py` | prepare 建 runner 時載入資產 |
| `tests/test_glossary_dump.py` | 新：dump 格式 / conflict 過濾 / 多書併集 / dry-run |
| `tests/test_nlp_real.py` | 擴充：資產注入後真實句 tok 命中（zh 肉棒、ja クリトリス）|
| `tests/test_nlp.py` | 擴充：dictionary 參數傳遞（mock pipe）|

## 6. 風險與緩解

- **dictionary 參數對某些模型無效/報錯** → spike 已實測 zh/ja 兩模型皆有效（2026-08-10）；
  若未來換模型失效 → 退化 dictionary=None + 記錄警告（follow-up: post-merge fallback）。
- **資產檔過大拖慢模型載入** → 資產只含人工確認詞（數量級百），無效能風險。
- **誤併**（模型把字典詞強行合併錯誤上下文）→ 只影響 tok 長度，POS 由模型自判；
  人工 refine 時可移除誤詞 → dump 重跑。
- **多書語言判定** → `--lang` 顯式指定優先；省略時依書 source_lang。