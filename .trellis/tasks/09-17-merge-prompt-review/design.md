# design — merge prompt katakana bug (B: 審查+修碼)

## 邊界

- 改：`trans_novel/agents/analyzer.py` 確定性投票鏈（`_count_votes`/`_resolve_votes`/`vote_merge_character` pragmatics 落點）+ `trans_novel/agents/prompts.py` `VOTE_MERGE_CHARACTER_SYSTEM` 條款 1/10/12 優先序文字。
- 改（P0）：`pragmatics.*` 子句級計票；`pragmatics.deixis` 由自由句拆成 relation sub-key（如 `self`、`addressed_main`、`addressed_shizune`，無法命名時用穩定 `someone1/someone2`），逐 relation 投票。
- 改（P1）：`illustrate_reference.hair/breast_detail/body` 小拆成 facet（hair length/texture/color；breast size/feature；body shape/size/feature），舊字串照收，不做全量 character schema 重構。
- 不改：translator/polisher 主鏈、`glossary.db` 寫入、`state/*_bad|good` 歷史目錄；`target/reading` 仍不走多數投票（09-17 裁示不動）。
- SSOT：`analysis.json` characters 為角色身份 SSOT；`character.json` 為逐章證據，不反寫。

## 契約與資料流

- 現狀鏈：`chapter_evidence[]` → `_count_votes`（整串 exact-match）→ `_resolve_votes`（多數→抽樣 tie-break→union/LLM）→ prompt（`vote_counts/resolved/unresolved`）→ LLM 自由裁決 → `vote_merge_character` 落點（`pragmatics_resolved` 權威覆寫）。
- 斷點實證 `[KNOWN]`：`analysis.json:3147-3157` 莉々子 deixis 7 種含 `アタシ` 句式各 1 票 + 1 種含 `あたし` 1 票 → 整串計票下 8-way 平票 → `resolved: 自稱「あたし」` 走抽樣 tie-break（抽樣本身已被 `あたし` 污染，見 `472-479`）。
- 第一性：原文 surface 是唯一真值；`アタシ`（片假名・莉々子）vs `あたし`（平假名・靜音）是人物聲音指紋，不可歸一化，不可多數洗掉（`HONORIFIC_PROSODY_POLICY`）。

## Tradeoffs

- T1 子句級計票 vs 整串計票：子句級（按 `。；！？` 拆）能讓 `アタシ` 子句 7 票勝 `あたし` 1 票，修 P0；代價是改 `_count_votes` 語義，影響既有 `test_evidence_merge/test_canonical_vote` 期望，需跑全量投票測試。
- T2 deixis 升格身份欄（R7 不並存）vs 維持非身份 union：升格防 `アタシ+あたし` 被 union 拼成雜燴；代價是平票全丟給 LLM，需條款 12 管住 LLM。推薦：僅 `pragmatics.deixis` 升格，其餘 pragmatics 維持 union。
- T3 prompt 文字優先序 vs 代碼強制：只改 prompt（surface>sampling）零迴歸但 LLM 可不從；代碼強制（子句多數先於抽樣）確定性止血。推薦雙軌：代碼 P0 + prompt 一行優先序聲明。
- T4 reading 代碼門 vs prompt 自律：`よの` 截斷、`ひいらぎさん` 敬稱殘留證明 prompt 條款 6/11 無執行力。加 `_sanitize_reading` 後處理（去敬稱/截斷置空），低風險。
- T5 schema 拆分邊界：`research/vote-distinct-census.md` 證明 `pragmatics.*` distinct率 0.86-1.00，host 整串投票失效，P0 必拆；`hair/breast/body` distinct率 0.68-0.71，只影響 rich LLM facet 對齊，P1 小拆即可；`human/source/target` distinct率低，不拆。

## P0 pragmatics design

- `_count_votes` 增加 pragmatics 子句/關係拆分層：
  - 一般 `pragmatics.tenor/stance/act/modality/register/target_voice`：先以 `_split_clauses` 拆子句，子句級計票；空/未知照舊視為 absence。
  - `pragmatics.deixis`：解析自稱與稱呼關係，輸出邏輯 leaf：`pragmatics.deixis.self`、`pragmatics.deixis.<relation>`。例：`自稱「アタシ」，稱波多江為「波多江くん」` → `self=アタシ`、`波多江=波多江くん`；無法抽 relation 時保留子句級 fallback，不丟原文。
  - relation key 優先用被稱呼對象（波多江/柊木/静音/莉々子）；無明確對象時用 deterministic `someone1/someone2`（按子句順序），避免 LLM/字串隨機漂移。
- `_resolve_votes` 對 `pragmatics.deixis.*` 視作 identity-like：不做 union；多數勝，平票再抽樣 tie-break，抽樣若與更強 surface 證據衝突則不得覆寫。
- `vote_merge_character` reconstruct 後要能把 `deixis` sub-key 合回可讀短句，供既有 downstream 的 7 欄字串 schema 使用；對外 schema 仍是 `pragmatics.deixis: str`，內部 vote leaf 才分 sub-key。

## P1 rich detail design

- `_rich_candidates` 對舊字串作輕量 facet parse，不改持久化 schema：
  - `hair`: `length` / `texture` / `color` / `surface`。
  - `breast_detail`: `size` / `feature` / `areola` / `nipple`。
  - `body`: `shape` / `size` / `skinny_or_fat` / `feature`（只抽明確命中的片段）。
- facet candidates 作為 `rich_candidates` 的補充區塊給 LLM；原始舊字串仍保留，遵守 LLM 輸出保護原則，不因 parse 失敗丟資料。

## Rollout / Rollback

- 最小 patch：`_count_votes(..., split_clauses=True)` 僅對 `pragmatics.*` 生效 + `pragmatics.deixis` sub-key/relation vote + `pragmatics.deixis.*` identity-like（不 union）+ prompt 條款 12 優先序一句話 + `_sanitize_reading`。
- 驗證：`uv run pytest tests/test_evidence_merge.py tests/test_canonical_vote.py tests/test_character_identity.py -q` + `ruff check trans_novel/agents/analyzer.py trans_novel/agents/prompts.py`；最小樣本重放莉々子 8 條 deixis 斷言 `pragmatics.deixis.self` resolved 為 `アタシ` 且不被 `あたし` 覆寫。
- 回滾：單 commit Revert 即可；不寫 state（驗證用記憶體樣本）。
