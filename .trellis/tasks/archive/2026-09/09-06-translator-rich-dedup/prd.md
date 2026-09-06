# translator 角色三重疊去重

## Goal

translator prompt 先建章級角色索引再去重：X-NER / speaker / 名 grep / 別名 grep 四信號併集定章內角色；characters 永不為空；批內再按說話人注 rich/pragmatics，`note` 全域一次。降 tokens 不損語用。

## Background（現況證據，不重議）

- `Analyzer.rich_bible_brief()` 零 caller（`analyzer.py:1215`）：所謂「rich 8 欄已注入三處」誤判。現行實注只有兩處：`style_brief` 角色行（含 note，`analyzer.py:1272-1280`）+ `render_pragmatics_lock` speaker 行 note（`prompts.py:1413-1416`）。rich/pragmatics 全量接入是本任務新建，不是去重現量。
- `render_pragmatics_lock` 現列出**所有**含可用 pragmatics 角色（`prompts.py:1381-1403`），`has_speakers` 只控制逐段行（`prompts.py:1389-1417`）。`speaker=None` 時仍可輸出全角色 profiles。
- speaker 白名單 = source + aliases（`dialog_attribution.py:49-59`），歸屬失敗回 `speaker=None/unresolved`（`dialog_attribution.py:203-232`）；非候選敘事段不寫 speaker meta。
- 別名命中已有確定性口徑：`terms_in` 按 source/別名篩文本、跳 provisional（`store.py:1148-1168`），可複用於角色名/別名 grep。
- translator 先按可翻譯段裁剪 speakers/statuses，對齊失敗逐段 fallback（`translator.py:208-226,236-257`）：rich 篩選集須與實際送入 batch 一致。
- reviewer/polisher 共用 full lock（`reviewer.py:91`、`polisher.py:464`）：本任務只動 translator 路徑，不偷渡共用 renderer 行為變更。

## Requirements

- R0 章級索引（四信號併集，任一命中即入索引）：`meta.speaker`（source/alias 白名單口徑，`dialog_attribution.py:49-59`）/ `<X-NER>` 內聯標註名 / 章文本 grep 角色名 / 章文本 grep 別名（複用 `terms_in` 跳 provisional 語意，`store.py:1148-1168`）。匹配一律 NFKC+casefold 正規化（design 口徑；speaker 值由白名單字面命中產生，正規化匹配為其超集不誤配）；`_character_note` note 查找仍字面相等（`prompts.py:1343`）不動。
- R1 永不空 + 小集合直通：傳入 translator 的 characters 嚴禁 `[]`；章索引為空時回退書級 characters + 記事件（`chapter_char_index_empty_fallback`），不靜默空注；過濾後 `count ≤ 3` 時直通書級全量 + 記事件（`chapter_char_index_small_passthrough`）——小集合省 token 有限，直通保上下文。
- R2 索引外角色：style/lock/rich 一律不注（連身份行都不給，章無關不佔 token）。
- R3 索引內批內去重：非當批說話人只留 style_brief 身份短行（`target(source)`，無 gender/note）；當批說話人（`meta.speaker` 命中且 status 非 unresolved/mixed）注 rich + pragmatics_lock。
- R4 unresolved/mixed 段不套強規則（沿用 PRAGMATICS_RULE §8）。
- R5 `note` 唯一性：從**所有** style 角色行移除 `note`；rich 區不帶 `note`；只在命中段 lock speaker 行保留一次 `｜note:`。
- 非目標：不改 analyzer schema、`_pragmatics_field_text`、speaker attribution、reviewer/polisher 注入。

## Acceptance Criteria

- [ ] 章索引證明：僅 X-NER 出現角色（無 speaker）仍入索引；僅別名 grep 命中角色仍入索引；索引外角色零注入。
- [ ] 永不空證明：空索引章回退書級 + 事件有痕；書級 characters 非空時回退後仍空即報錯（translation.py 守衛；書級無 characters 的書不受影響）。
- [ ] 小集合直通證明：過濾後 `count ≤ 3` 的章傳書級全量 + `chapter_char_index_small_passthrough` 事件有痕。
- [ ] 最小 batch 證明（含 speaker A + 索引內非說話人 B + null/mixed 段）：A 有 rich + pragmatics 且 `｜note:` 僅一次；B 僅身份行；null/mixed 段不套角色強規則。
- [ ] 翻譯章人名/語氣無退化（試點 ch6/11/14/15 抽查 + review 零新增 terminology/pronoun）。
- [ ] `uv run ruff check .` + 相關既有 prompt 回歸綠；不新增 prompt 專門單測（2026-09-04 硬約束）。

## Decisions

- 注入口徑 = A（2026-09-06 主上定案）：rich 只注當批說話人；非說話人只留身份行。
- 章索引 = 全標記併集 + 永不空（2026-09-06 主上定案）：X-NER/speaker/名grep/別名grep 任一命中即入章索引；空索引回退書級記事件，禁 `characters=[]`。
- 小集合直通（2026-09-06 主上定案）：`count(filtered) ≤ 3` 即傳書級全量記事件，不做章過濾。

## Out of scope

- analyzer known_context（sibling）；merge 閘（sibling）。

## Dependencies

- 依賴 `09-06-known-context-distill` 的說話人定義一致（speaker 歸屬口徑）；speaker null 修復（`09-06-speaker-null-fix`）未合前，本任務驗收以有歸屬段為準。Staged 後半。
