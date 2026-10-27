# Implement: 確定性補引號 + 偵測計數

調度硬約束：串行，一次一個 agent。上一任務教訓：子代理可能因免費額度中斷 → 派前確認可用；
中斷時 orchestrator 直接接手（實測 `tre-2` 曾因額度失敗且無殘留改動）。

## Lane 1（實作）

1. **`trans_novel/postprocess/punct.py`**
   - 新增 `_QUOTE_GLYPHS = "「」『』“”‘’\"'"` 與 `_needs_dialogue_wrap(target, source) -> bool`
     （三個觸發條件見 design §1；源文須 `「…」` 完整外殼，譯文須全集合缺席）。
   - 新增 `restore_missing_dialogue_quotes(target, source) -> tuple[str, bool]`。
   - 新增 `count_missing_dialogue_quotes(texts, sources) -> int`（純偵測，邏輯段層級判定）。
   - `normalize_zh_segments(texts, continuations=None, sources=None)`：`sources` 選填、
     與 `texts` 等長，**`None` 時行為必須與現行 byte 相同**；補引號在 `_normalize_with_quote_state`
     **之前**執行；`cont=True` 歸同一邏輯段，`「` 補首段、`」` 補末段；`sources` 長度不符 → `ValueError`。
2. **三個呼叫點**（皆已有 `.source`）
   - `pipeline/translation.py:737`（章末，`text_segs`）
   - `pipeline/annotations.py:210`（EPUB 註釋邏輯段）
   - `pipeline/docx_styles.py:189`
   一律傳 `sources=[seg.source for seg in ...]`；translation.py 額外取修復前計數，
   經 `self._runtime.log_event(store, "punct_dialogue_quotes_restored", chapter=ci, candidates=n, repaired=m)`
   上報（helper 見 `pipeline/runtime.py:161`；store 若不在作用域，從既有參數串接，勿新开管道）。
3. **測試**（`tests/test_newfeatures.py::TestPunct`，不開新檔）
   - 整段對話＋譯文零引號 → 補 「」
   - 譯文已有 `「`／`“`／`‘’` 任一 → 不動（全集合陷阱的回歸點）
   - 源文行內詞語級（`…、「恋バナ」…`）→ 不補
   - 源文 `「…」他说`（引號後还有敘述）→ 不補
   - `cont` 群組：首段補 `「`、末段補 `」`
   - 幂等：補完再跑一次結果不變
   - `sources=None` 與舊行為相同（既有斷言不得改）
   - `sources` 長度不符 → `ValueError`

驗證指令（貼實際輸出）：
- `uv run pytest tests/test_newfeatures.py -q`
- `uv run pytest tests/ -q`
- `uv run ruff check trans_novel tests`
- 語料回放（唯讀、不寫 state）：對 `state/…_All/chapters/*.json` 跑計數腳本，
  預期 `candidates ≈ 242`（本任務 research 實測值）、補後 `「` 段數由 0 → ≈242。

## Lane 2（品質檢查）

- 逐條對 `prd.md` A2-A5 取證；確認 `sources=None` 未改舊行為（既有標點斷言全綠）。
- 確認 diff 只含允許檔案；`state/` 零改動（`git status --porcelain state/` 應無新增改動）。
- 混體/占位殘留 grep；全量 pytest 一次。
- 不合格 → 回 Lane 1 同 session 修。

## Lane 3（spec）

- `prompts-conventions.md` §25 擴充「確定性補引號」契約（觸發三條件、全集合陷阱、幂等、
  與字形收斂的先後序）。
- 新增 `.trellis/spec/backend/llm-io-forensics.md`：`merged/llm_pairs_*.jsonl` 的
  `request.stage` 分流、`[i] 源文` 與 `translations[i]` 等長對位法、日誌可能比 target 舊的陷阱、
  判「有無引號」必須用全集合。`backend/index.md` 掛索引行。

## Rollback 點

- Lane 1 前：無副作用。
- Lane 1 後回退：`git checkout -- trans_novel/postprocess/punct.py trans_novel/pipeline/{translation,annotations,docx_styles}.py tests/test_newfeatures.py`。
- 語料永不因本任務自動重寫（重跑 postprocess 是另案）。

## 未納入

- 歷史語料 254 段的實際落地（需批准重跑）。
- 行內詞語級引號的語義級插入。
- `10-24` 之外的其他 target（zh 簡體）補引號策略（本契約只在 zh_TW 路徑生效）。
