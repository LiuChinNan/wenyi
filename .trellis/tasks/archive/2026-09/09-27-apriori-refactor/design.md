# design — apriori-refactor（全改，09-27 主上拍板）

## 邊界

- 新增 `trans_novel/agents/apriori.py`：泛型頻繁閉項集＋序列規則 core，**零日語字面**（grep 斷言鎖死）。
- 日語適配：NFKC／n-gram 候選／開頭-句末位置抽取收成 adapter 函數（與 core 同模組或 `voice_cues_ja`，由實作選一處，不散落）。
- 改寫 `voice_classifier.py` 內部：`_extract_habitual_phrases` → core 調用（輸出契約 `(phrase, speaker)`＋錨點不變）；`ordered_pairs`／`build_ordered_pair_rules` 內部改序列規則（同 span 同句 transaction 邊界保留）。
- Freeze：`build_voice_rules`／`suggest_speakers`／`rules_to_regex_dump` 簽名＋回傳形狀；overlay abstain 語義；dump 巢狀＋`__punct__`；`normalize_text`、`is_direct_quote` 不動。
- 不碰：LLM、HanLP／sidecar、dump→matcher 讀回、glossary DB、state 格式。

## 資料流

```text
confirmed 直引 spans
 → transactions: [{items: frozenset[cue], seq: [cue…], speaker, anchor: ch:seg}]
 → frequent CLOSED itemsets（support＝distinct segments／該 speaker 段總數，min_support 常數）
 → rules：confidence／lift→decisive／supporting（沿用既有角色語義，不另發明）
 → sequential rules（保序、同 transaction 邊界內）：取代有序 pair 挖掘；min-2 distinct anchors 保留為序列支持門檻
 → 既有 overlay／dump／roster 過濾原樣消費
```

- 閉項集去冗：被同支持度超集包含的子串不輸出；`ベラベラ` 族收斂＋10 段錨點；`ジャパニーズ` 類自然入選（無書名特例）。
- 序列 vs 舊方向 key：舊 `(a,b)≠(b,a)` 語義由序列保序覆蓋；逐條新舊對帳（anchors 對齊）為驗收必要項。

## 相容與遷移

- 外部形狀全凍；行為**允許變**（全改代價）：逐章口徑重跑＋stop 重估為必做門檻；若增益仍≈0，stop 維持。
- 測試：core 單元測試用合成語言無關 fixture；既有 `TestQuoteSpanOrderedPairs` 等按新內部同步；`TestVoiceRulesDump`＋roundtrip 不破。
- 回滾：單 commit revert；新舊規則對帳表留 research。

## 取捨

- 全改 blast radius 含 overlay（主上已接受）；不另設 flag／雙路徑（one spec）。
- 序列算法選 PrefixSpan 方向輕量實現，不引入外部依賴（stdlib only）；頻繁項集用樸素閉包（語料小：千級 transaction），不搬 FP-Growth。
