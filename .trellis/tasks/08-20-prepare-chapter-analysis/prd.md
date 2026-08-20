# prepare 逐章分析三階段證據管線

## Goal

現行 `prepare` 只用 3 點抽樣(首/中/尾章各 2800 chars)做全書 style/角色/術語分析,抽樣外章節分散出現的角色與術語永遠漏掉。目標:把 prepare 升級為三階段證據管線——抽樣熱身 → 逐章分析 → 書級彙總回寫,讓全書 scope 由全章證據彙總產生,而非抽樣盲猜。

## Requirements

1. 保留現行抽樣熱身:3 點抽樣 → 書級 style/角色/術語 draft(strong tier),作為逐章分析的 context 與早期 glossary seed。抽樣輸出不再是最終書級 scope。
2. 逐章分析:每章在既有 digest(fast tier)之外,新增結構化分析(cheap tier)——該章出現的角色(characters)、術語(terms)、與全書風格基準的偏差(style_delta)。逐章結果落盤 chapter.meta,冪等可續跑。
3. 書級彙總:由全部章節證據彙總出權威 characters/terms 清單(純 Python 合併,零 LLM),覆寫 analysis.json;style 以抽樣 strong 分析為 SSOT,逐章 style_delta 聚合為 notes;glossary.db 以彙總結果重 seed,first_chapter 用真實最早出現章。
4. 續跑冪等:已有 digest/analysis 的章跳過;彙總為純計算每次重算自愈;不重複消費 LLM。

## Constraints

- 逐章分析 tier 用 cheap,不得升 strong(成本契約);strong 僅限抽樣熱身與既有 reduce。
- 單章分析失敗不得中斷管線(Agent 契約:回退預設值)。
- 老書相容:既有 analysis.json / 無 chapter_analysis 的章節不崩潰,能正常續跑。
- 角色/術語 shape 與書級一致(source/target/reading/gender/note)。
- 不新增 config 面,沿用 `book_understanding` + `prescan_concurrency`。

## Acceptance Criteria

- [ ] 對一本真實書跑 `prepare`:每章 `meta.chapter_analysis` 非空(含 characters/terms/style_delta)。
- [ ] `analysis.json` 的 characters/terms = 全章證據彙總結果,含抽樣外章節出現的角色(可觀測:對照事件日誌與彙總清單)。
- [ ] `glossary.db` 含彙總後角色/術語,`first_chapter` 為真實最早出現章(非 0)。
- [ ] 續跑第二次:事件日誌顯示已分析章節被跳過,無重複 LLM 調用。
- [ ] `pytest` 全綠;既有 analysis.json(無 chapter_analysis)讀取不崩。
- [ ] style_delta 非空時寫入 `analysis["style_deltas"]`,style 主欄位仍為抽樣 strong 結果。
