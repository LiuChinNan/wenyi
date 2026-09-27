# Refactor voice rules to generic Apriori

## Goal

把口頭禪／共現挖掘重建成**跨書通用的關聯規則框架**：同一套 transaction／item／support／closed-itemset 語義適用任何書、任何語言適配器；本書日語只是第一個 adapter。matcher 行為零變（先重構挖掘層，不動計票與 overlay 語義）。

## Background（已確認事實）

- 現行 `_extract_habitual_phrases`（`trans_novel/agents/voice_classifier.py:271-307`）：5–8 字滑窗、occurrence 計數、每人前 12——同一段重複 68 次灌成 12 規則（`ベラベラベ` 68 occurrences／10 distinct 段），`ジャパニーズ`（2 distinct 段）被擠出。
- 現行有序 pair（`build_ordered_pair_rules`）是手寫方向 key，不是序列挖掘；09-25 即問過有序 a-b-c 語義（`research/quote-span-ordered-inline.md` §2）。
- 逐章口徑下 pair overlay 增益為 0（`research/recheck-per-chapter.md`），pair 家族 stop；本次重構先保等價，不承諾增益。
- dump view-only、matcher 不讀回；`__punct__`＋`$` 佔位（R7）維持。

## Requirements

- R1：泛型核心：transaction＝一段 confirmed quote-span（含 speaker 標籤）；item＝cue 出現（通用文法項＋挖掘項）；support＝含該項集的 **distinct `ch:segment`** 比例（禁 occurrence 計數）。
- R2：closed／maximal itemsets 為去冗正規形：被同支持度超集包含的前綴／子串不輸出；輸出項附完整支持段錨點（provenance 不丟）。
- R3：語言適配器邊界：分詞／正規化／候選生成屬 adapter（日語：NFKC＋n-gram＋開頭/句末位置）；頻繁項集／閉包／規則生成屬與語言無關 core，不准出現日語字面。
- R4：介面 freeze：`build_voice_rules`／`suggest_speakers`／`rules_to_regex_dump` 簽名與回傳形狀不變；`TestVoiceRulesDump`＋roundtrip＋逐章對帳全綠且數字一致。
- R5：序列擴展進首 proof（主上全改定案 09-27）：有序 pair 改序列規則挖掘，同 span 同句為 transaction 邊界；overlay 語義 freeze，逐章對帳＋stop 重估成本已接受。

## Acceptance Criteria

- [x] 同快照：有序規則新舊逐條可對帳（9/9 keys＋anchors 全一致，`research/recheck-apriori.md`）；matcher 四態逐章 base-vs-pair Δ=0（全改後 base 數字自然漂移，stop 維持）。
- [x] `ベラベラ` 族收斂（12 灌榜→4 maximal，支持 8–10 段；09-27 主上選 A 接受 4-maximal 為收斂）；`ジャパニーズ` 類（≥2 distinct 段）入選不再被擠出——通用支持度定義自然成立，無書名特例。
- [x] core 含零日語字面（`tests/test_apriori.py::TestCoreHasNoJapaneseLiteral` grep 斷言）；adapter 與 core 模組邊界清晰（`apriori.py` vs `voice_classifier.py`）。
- [x] overlay 回歸：逐章口徑重跑＋stop 重估（Δ=0，stop 維持）；有序規則新舊逐條可對帳（anchors 對齊）。
- [x] `uv run ruff check .`（本任務檔全綠）＋`uv run pytest tests/test_voice_classifier.py tests/test_speech_web.py -q` 全綠（含新增 `tests/test_apriori.py`，116 passed）。

## Out of Scope

- 序列挖掘實作（第二階段）；dump 形狀變更；matcher 計票／overlay 語義變更；LLM；新 fallback／雙格式。

## Open Questions

- 無（Q1 全改 09-27：滑窗＋有序 pair 一併序列重構）。
