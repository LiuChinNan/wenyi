# implement — apriori-refactor（全改）

## Checklist（順序執行）

1. `apriori.py` core：transactions／distinct-seg support／frequent closed itemsets／confidence-lift rules；零日語字面；合成 fixture 單元測試。
2. 日語 adapter：NFKC＋n-gram 候選＋位置抽取；與 core 邊界清晰。
3. `_extract_habitual_phrases` → core 調用；輸出契約＋錨點不變；`ベラベラ` 收斂＋`ジャパニーズ` 入選斷言。
4. 序列重構 `ordered_pairs`／`build_ordered_pair_rules` 內部（邊界同 span 同句保留）；新舊有序規則逐條對帳。
5. 全量測試同步：既有 position／overlay／dump 測試＋roundtrip；core grep 無日語字面。
6. 逐章口徑重跑＋stop 重估，存 `research/recheck-apriori.md`；ruff／pytest 全綠。

## Validation

- `uv run ruff check .` 全綠（任務檔；全倉他 lane 既有錯不碰）
- `uv run pytest tests/test_voice_classifier.py tests/test_speech_web.py -q` 全綠
- 逐章對帳報表＋stop 判定；STATE_UNTOUCHED（除批准 dump 重建）

## Risky files / rollback

- 高危：`voice_classifier.py` 挖掘內部、`tests/test_voice_classifier.py`、`tests/test_speech_web.py`（MISC 他 lane hunks 不碰，有衝突回報）。
- 回滾：單 commit revert；對帳表留檔。

## Follow-up before start

- `implement.jsonl`／`check.jsonl` 各 ≥1 實條目；本三件審查通過後才 `task.py start`。
