# merge prompt kana bug review

## Goal

審查 merge 系列 prompts（`MERGE_CHARACTER_*` / `VOTE_MERGE_CHARACTER_*` / `VOTE_MERGE_TERM_*` / `GLOSSARY_MERGE_*`）為何把錯誤 `reading` 凍結放大，輸出可落地的 prompt 修復方案。只讀 `state/..._All/*.json` 為最新證據，不寫回 state。

## Background（confirmed facts，以 `state/..._All/*.json` 為準）

- 章證據投票（`analysis.json character_conflicts`）：`与野莉々子 pragmatics.deixis` 多數票寫自稱「アタシ」（片假名，5+ 票：`自稱「アタシ」稱波多江為「波多江くん」` 等），僅 1 票寫「あたし」；`resolved` 卻取抽樣 `稱呼主角「秀一」「秀一くん」，自稱「あたし」`（reason=抽样）。
- 書面真值（同目錄 `chapters/*.json` source）：`アタシ` 107 次 vs `あたし` 90 次；抽查 `ch10/ch13` 莉々子口吻段全用 `アタシ`（如 `アタシが攻めるつもりだったのに`），故多數票片假名與源文 surface 一致，resolved 平假名反與源文衝突。
- 同型污染：`ＯＬさん reading オーエルさん`（片假名）、`与野莉々子 reading よの`（截斷）、`柊木静音 reading ひいらぎさん` / `羽根田あやめ reading はねだせんせい`（敬稱混入）、`大海渡幸代 reading` 多候選拼接；`character.json` 章級更散（`オールさん/おーえルさん/与野 りりこ/はたえくん`）。

- `state/..._All/analysis.json` n=18：`ＯＬさん→オーエルさん`（片假名）、`与野莉々子→よの`（截斷）、`柊木静音→ひいらぎさん`（敬稱混入）、`羽根田あやめ→はねだせんせい`（敬稱混入）、`大海渡幸代→おおみわたるこうよしろじゅう。...`（多候選拼接）、`刑部璃憂→りゆうさん`。
- `character.json` 章級更亂：同 `ＯＬさん` 在 ch2 `オールさん`、ch4 `おーえルさん`；`与野→与野 りりこ`（空格+漢字混入）；`波多江くん→はたえくん`（敬稱殘留）。
- 對照真值修正：`analysis.json` final deixis 的 `あたし` 是被抽樣 tie-break 覆寫後的結果，不是可靠 source surface；最新可用 state 證據顯示与野莉々子 source-surface 應保留 `アタシ`。reading 與 deixis 必須分層處理。
- Prompt 現狀（`trans_novel/agents/prompts.py`）：
  - `_ANALYZER_ENTITY_FIELDS: reading=读音(可空)`，無表記規範（平/片假名何時用、去敬稱、禁止截斷/拼接）。
  - `MERGE_CHARACTER_SYSTEM:5` + `VOTE_MERGE_CHARACTER_SYSTEM:2/4` 明確 `target/reading 不走多數投票，保留既有/抽樣值` → 初始錯 reading 被凍結。
  - `GLOSSARY_MERGE_SYSTEM` 只約束 target 純中文，無 reading 校驗（`prompts.py:1174-1189`）。
  - `merge.py:apply_merge_plan` 吸收 `plan[reading]`、缺失才補，無歸一化。
- 第一性：`reading` 用途 = 音譯消歧 + `lookup_names_ja.py` 查詢 + `picker.py` 讀音錯配檢查。必須是 source 基底形的 canonical 發音，不含敬稱/自稱/截斷。

## Requirements

- R1：用第一性原則重定義 `reading` 契約（平假名為主、外來語片假名例外、去敬稱/後綴、禁截斷/拼接/空格混入）。
- R2：對抗性審查 merge 4 組 prompts，逐條列 bug（file:line + 觸發證據 + 嚴重度）。
- R3：`geju` 開大格局（理想 reading 管線），`goudi` 收斂最小可行修復（prompt-only，禁改 DB schema）。
- R4：`code-review` 視角輸出 prompt diff 建議，保持 `GLOSSARY_TARGET_BOUNDARY_POLICY` / 雙語政策不破。
- R5：只讀 state，不回寫 state；不新增單元測試 for prompts（調度硬約束）。

## Acceptance Criteria

- [ ] `design.md` 含 reading 契約 + 4 組 prompt 缺陷表（含 file:line + state 證據）。
- [ ] `implement.md` 含串行 lanes（對抗→geju→goudi→code-review→implement）與驗收命令。
- [ ] 修復建議只動 `prompts.py`（+ 可選 `merge.py` 歸一化），不動 state JSON。
- [ ] `implement.jsonl` / `check.jsonl` 各 ≥1 條真實條目。

## Out of Scope

- 不回寫 `state/..._All/*.json`；不跑全書重分析；不改 glossary DB schema；不為 prompt 新增單元測試檔。
- 不處理譯名選字（target）爭議，只處理 reading 假名表記。

## Open Questions

- Q1（已答）：只用 `state/..._All/*.json` 為準 → 是，用戶已確認。
