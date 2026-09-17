# design — merge prompt kana review

## 邊界

- 改：`trans_novel/agents/prompts.py`（`_ANALYZER_ENTITY_FIELDS` reading 定義、`MERGE_CHARACTER_*`、`VOTE_MERGE_CHARACTER_*`、`VOTE_MERGE_TERM_*`、`GLOSSARY_MERGE_*`）。
- 可選：`trans_novel/glossary/merge.py:apply_merge_plan` 加 reading 歸一化（去敬稱/轉平假名/拒截斷），不改簽名。
- 不改：state JSON、DB schema、`GLOSSARY_TARGET_BOUNDARY_POLICY`、雙語政策。

## reading 契約（第一性）

- 用途：音譯消歧 + `lookup_names_ja` 查詢 + `picker` 讀音錯配檢查 → 必須 canonical 發音。
- 規則：
  1. reading（人名讀音）以 canonical 全名讀音為準；人名讀音以平假名為主，但外來語轉寫等本無漢字訓讀者可用片假名。deixis 自稱引用則必須忠於源文 surface：莉々子是 `アタシ`（`chapters` 源文 107 次），不得被 tie-break 改寫為 `あたし`。
  2. 去敬稱/後綴：`さん/くん/ちゃん/先生/教授/女史` 不得入 reading（`ひいらぎさん→ひいらぎしおん` 全名補全方向，`はねだせんせい→はねだあやめ`）。
  3. 禁截斷/拼接：`よの`（与野莉々子全名應 `よのりりこ`）拒收；`おおみわたるこうよしろじゅう。...` 多候選拼接拒收；禁空格混漢字（`与野 りりこ`）。
  4. `ＯＬさん→おーえるさん`（平假名），現 `オーエルさん/オールさん/おーえルさん` 三形皆錯。

## 缺陷表（對抗性審查）

| ID | file:line | 觸發證據 | 後果 |
|----|-----------|----------|------|
| B1 | `prompts.py:618` `_ANALYZER_ENTITY_FIELDS reading=读音(可空)` | 無表記規範 → `オーエルさん`、`よの`、`りゆうさん` 全通過 | 源頭污染 |
| B2 | `prompts.py:752` `MERGE_CHARACTER_SYSTEM:4-5` 保持 source 不變 + 語言裁決豁免 reading | reading 豁免雙語裁決 → 片假名殘留 | 放大 |
| B3 | `prompts.py:821-824` `VOTE_MERGE_CHARACTER_SYSTEM:1` 多數→抽樣 tie-break | `与野莉々子 deixis` 多數票 `アタシ` 被抽樣 `あたし` 覆寫（reason=抽样），與 `chapters` 源文 107 次 `アタシ` 衝突；`よの`、`はねだせんせい` 同鏈被凍結 | 凍結+逆轉 |
| B4 | `prompts.py:1174-1181` `GLOSSARY_MERGE_SYSTEM` 無 reading 校驗 | merge 吸收錯 reading（`merge.py:76`） | 寫入 |
| B5 | `merge.py:65-79` `apply_merge_plan` 無歸一化 | `オールさん` vs `おーえルさん` 無法收斂 | 管線缺口 |

## geju（大格局）vs goudi（收斂）

- geju 理想：analyzer 產 canonical reading + nlp-fix 校音 + merge 只接受校驗過 reading + glossary audit 閘門。
- goudi 最小可行：只加 prompt 約束（reading 表記 4 條 + merge 拒收規則 + VOTE 凍結例外），`merge.py` 加 10 行歸一化；不動管線。
- 採 goudi：prompt-only，驗收靠既有迴歸測試。

## Trade-offs

- 平假名統一 vs 外來語片假名保留：以外來語 `原語:` 標記為界，前者預設。
- 全名補全（`よの→よのりりこ`）需 LLM 回退，不做確定性推導，防捏造。
