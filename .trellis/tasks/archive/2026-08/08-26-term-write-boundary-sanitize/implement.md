# Implement：語言對規則引擎 + 人機分工（v2）

## 順序

### Phase A：規則引擎（R1）
1. **store.py：`LanguagePairRules` + `LANGUAGE_PAIR_RULES` + `validate_target_for_pair`**
   - dataclass frozen；dict 資料僅填 `ja->zh-TW`。
   - predicate 回 None=valid / reason=str；空 target 直接 valid。
   - 刪 `_sanitize_term_target`（含 docstring 例子）。
2. **store.py 接線**：`validate_term_input`、`upsert_term` 改呼叫 validator（reason→抛錯/`"rejected"`）。
3. **analyzer.py**：`normalize_chapter_evidence` 改呼叫 validator（reason→skip）。
4. **測試（先行紅）**：
   - 7 條 state 汙染 negative fixtures 全 reject（含 `莉々子`/`与野莉々子`——々 案）。
   - 純中文通過；「ー」豁免通過；空 target valid。

### Phase B：source-only + CLI（R4）
5. **store.py**：manual 建立路徑允許空 target → status=`source_only`；set/refine 寫入後轉 `ok`。from_row 容忍。
6. **cli.py：`glossary-set <epub> <source> <target>`**——過規則驗證，失敗報錯不寫。
7. **cli.py：`glossary-refine <epub> <source> [--dry-run|--apply]`**——重用 glossary prompt 元件；fake client 測試 dry-run 提案與 apply 寫入。

### Phase C：審查規則化（R3）
8. **移除 reviewer LLM 路徑**：cli `_run_glossary_review` verdict 改規則引擎輸出；刪 LLM reviewer 呼叫與無消費者的 prompt 常數。人工 keep=1 白名單邏輯不動。
9. **cli 測試**：規則 pass→keep、fail→noise（帶原因）。

### Phase D：結構化 prompt（R2）
10. **prompts.py**：新增 `$target_rules` 變數生成（從 LANGUAGE_PAIR_RULES）；4 生產者模板改 guide-word/rule/example 風格並補 zero-Japanese 硬規＋例：
    - extractor（補注入+例）、analyzer fields（~478）、vote-merge（~687-700）、history/refiner（~802-834）。
11. **prompt 斷言測試**：4 模板含硬規句與 `$target_rules` 注入。

## 驗證命令

```bash
uv run ruff check trans_novel tests
uv run pytest tests/test_glossary.py tests/test_glossary_agents.py tests/test_cli_glossary.py -q   # 或實際 cli 測試檔名
uv run pytest -q   # 全量收尾
# negative fixtures 快檢
uv run python - <<'PY'
from trans_novel.glossary.store import validate_target_for_pair, LANGUAGE_PAIR_RULES as R
for t in ["媒體（マスコミ）","サラリーマン（上班族）","ハーレム／後宮",
          "食衣病毒（通稱「服食ウイルス」）","莉々子","与野莉々子","研討課／ゼミ"]:
    print(t, "->", validate_target_for_pair(t, R["ja->zh-TW"]) or "VALID")
PY
```

預期：7 行全部輸出 rejection reason（非 VALID）；`冰箱`、`部室（社團室）`、`ー` 相關案例 VALID。

## Review gates

- Gate 1（Phase A 後）：negative fixtures 全 reject + glossary 測試綠。
- Gate 2（Phase B/C 後）：CLI 測試綠；reviewer 移除後 pipeline 不炸。
- Gate 3（全完成）：trellis-check 全範圍 + code-review skill。

## Rollback

- revert commit；無 schema migration。LANGUAGE_PAIR_RULES 為純資料。
