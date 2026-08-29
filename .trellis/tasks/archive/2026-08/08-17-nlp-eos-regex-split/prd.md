# PRD — 句子切分器：EOS 模型與 repo SENT_SPLIT 分流

> **[DEPRECATED by 2026-08-17 主上裁示：移除段內切句]** ——
> 本任務的「句子切分器三態分流」設計（token_eos + EOS 模型 / repo
> `_SENT_SPLIT`）已整棵退役：新契約改為「每段一個 sentence = 整段原文
> （``segments[].sentences = [source]``，由 ``HanLPRunner._sentence_projection``
> 統一投影）」；`token_eos` 欄位移除、EOS 模型不再載入。完整裁示與遷移
> 見 `.trellis/tasks/08-17-nlp-util-grep-context/prd.md`。本檔案僅保留
> 決策軌跡（保真實測 14/14、`_SENT_SPLIT` 語意），不作為現行契約。

## 背景

- 實測（2026-08-17）：HanLP MTL tok/fine 對段尾字元有系統性吞字缺陷（7/9 案例）。
- EOS 句分割模型（UD_CTB_EOS_MUL）實測 14/14 保真，但切句邊界不穩。
- repo 自研切句 `ingest/segmenter.py:_SENT_SPLIT = re.compile(r"(?<=[。．.!！？?…\n])")`——保真天然成立、規則可預期。
- 現況：`token_eos: auto` 從未載入 EOS 模型，`segments[].sentences` 3642 段中 0 段有。

## 需求（主上裁示，2026-08-17 三連修）

**句子切分器三態分流**：

| token_eos | ja | zh/en |
|---|---|---|
| `auto`（預設） | repo `_SENT_SPLIT`（regex） | HanLP EOS 模型（UD_CTB_EOS_MUL） |
| `yes` | HanLP EOS 模型 | HanLP EOS 模型 |
| `no` | repo `_SENT_SPLIT`（regex） | repo `_SENT_SPLIT`（regex） |

- **保留** HanLP EOS 模型載入鏈（zh/en 後續測試要用）。
- tok/pos/ner 不動。

## 範圍

### 要做
1. `trans_novel/nlp/runner.py`：
   - `eos_enabled` / `_eos_model_name_for` 語意改為「此模式用 EOS 模型」：`yes` 或（`auto` 且語言 ≠ ja）
   - `_sentence_projection`：EOS 模型模式 → 現況 HanLP 路徑（`\u3000` 保護 + 保真守則）不變；regex 模式（`no` 或 auto+ja）→ `{"sentences": [s for s in _SENT_SPLIT.split(source) if s]}`（join == source 天然成立）
   - `run_document` 跳過判斷加 D4 補查：regex 模式且 sidecar 有效但任一段缺 `sentences` → 不跳過（重標補）
2. `trans_novel/config.py` / `config.yaml`：`token_eos` docstring/註解更新三態語意；欄位名/值/現值（auto）不動
3. 測試：`tests/test_nlp.py` 新增 auto 分流測試（ja→regex、zh→EOS 模型）+ regex 保真測試；既有 EOS 測試保留（yes 語意不變）；`tests/test_nlp_digest.py` 檢查 analyzer_id 語意（auto+ja 無 eos 段）

### 不做
- 不動 MTL tok/pos/ner 模型與輸出。
- 不重譯已譯內容（auto+ja：analyzer_id byte 相容 → digest 不變）。
- 不修改 `ingest/segmenter.py`（`_SENT_SPLIT` 為既有 SSOT）。
- 不新增 config 欄位。

## 驗收標準

1. `uv run pytest tests/test_nlp.py tests/test_nlp_digest.py tests/test_config.py -x -q` 全綠
2. 全測試套件綠
3. auto+ja 真書重跑 `prepare-nlp`：每段產 `sentences`；`"".join(sentences) == source` 100%；analyzer_id 無 `eos:` 段（byte 相容）；`meta.nlp_digest` 不變（不重譯）
4. `yes` 模式行為不變（含 analyzer_id 附 eos 段）
5. regex 保真：含 `\u3000` 段、`…` 段、無標點長句皆 join == source