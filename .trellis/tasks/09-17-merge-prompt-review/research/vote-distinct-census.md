# vote distinct 率普查（2026-09-17）

來源：`state/..._All/analysis.json: character_conflicts`（101 條）+ `character.json`（81 條章證據）。只讀，未寫 state。

## host 投票鍵（character_conflicts，整串 exact-match）

| key | n | avgVotes | avgDistinct | distinct率 | 全1票率 |
|---|---|---|---|---|---|
| pragmatics.deixis | 9 | 6.67 | 6.67 | 1.00 | 1.00 |
| pragmatics.target_voice | 10 | 6.30 | 6.20 | 0.98 | 0.90 |
| pragmatics.tenor | 10 | 6.30 | 6.20 | 0.98 | 0.90 |
| pragmatics.act | 10 | 5.80 | 5.70 | 0.98 | 0.90 |
| first_chapter | 10 | 7.30 | 6.90 | 0.95 | 0.70 |
| pragmatics.register | 10 | 6.10 | 5.60 | 0.92 | 0.70 |
| pragmatics.modality | 10 | 5.80 | 5.30 | 0.91 | 0.70 |
| pragmatics.stance | 10 | 6.30 | 5.40 | 0.86 | 0.60 |
| reading | 10 | 7.30 | 4.40 | 0.60 | 0.30 |
| target | 7 | 9.43 | 3.29 | 0.35 | 0.00 |
| source | 5 | 11.20 | 3.20 | 0.29 | 0.00 |

判讀 `[COMPUTED, HIGH]`：`pragmatics.*` 整串投票基本失效（distinct率 ≥0.86，全1票率 ≥0.6；deixis 100% 假平票）。`target/source` 健康（0.29-0.35），不需動。

## rich 自由句（character.json 章證據，未走 host 票，走 LLM 綜合）

| key | n | distinct | distinct率 |
|---|---|---|---|
| note | 81 | 80 | 0.99 |
| illustrate_reference.breast_detail | 58 | 41 | 0.71 |
| illustrate_reference.hair | 52 | 36 | 0.69 |
| illustrate_reference.body | 66 | 45 | 0.68 |
| age | 72 | 39 | 0.54 |
| human | 81 | 3 | 0.04 |

判讀 `[COMPUTED, HIGH]`：`hair/breast/body` 拼串（`長度/質地/顏色` 一句）distinct率 ~0.7，同病但只影響 LLM facet 對齊（`_rich_candidates` 整串排序），不直接翻盤。`human` 0.04 健康，不拆。

## 結論

- 必拆/必修（host 翻盤路徑）：`pragmatics.deixis`（1.00/1.00）+ `target_voice/tenor/act`（0.98/0.90）。修法優先子句級計票（零 schema 變），deixis 另做 token 級（`アタシ/あたし/わたし/俺`）。
- 次拆（LLM 對齊）：`hair/breast_detail → {size/feature}`、`hair → {length,texture,color}`。P1，舊字串照收。
- 不拆：`target/source/human`、`tenor/stance` 全文（子句票已夠）。
