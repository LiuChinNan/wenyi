# 歸併機制重構：merge by subkey

> parent：`09-01-refactor-analyzer-prompts`。證據：parent `research/prompt-review-findings.md` §5b。

## Goal

把「逐章證據 → 回寫書級」的歸併改為**真正的 merge by subkey**：
host 確定性逐葉鍵組裝為主，LLM 只裁決真正的歧義；merge/voting 從書級分析本體
移出（書級分析=純基準，回寫發生在歸併步驟）。

## 現狀事實（為何要改）

- host 投票只權威覆寫 3 個 identity 欄位（target/reading/gender，analyzer.py:64）；
  `_CHARACTER_FIELDS` 其餘全部屬 `_RICH_FIELD_SET`，被 `_is_rich_leaf` 排除出計票
  （analyzer.py:108-111,355-356）——08-21-canonical-dealias-majority-vote/design.md
  的既有決策。
- 後果：vote_merge_character 中 rich 欄位（human/age/note/sexual_*/illustrate_reference）
  = `_parse_rich_field(LLM 整包輸出, base)` 整包採用（analyzer.py:927-931），
  host 只驗形狀 → **子鍵合併對 rich 欄位不存在**；LLM 重寫可漂移、可丟失章節證據。
- digest 閘已存在（證據不變 → 零 LLM，understanding.py:1242-1245）——保留。

## Requirements

- R1 **rich 欄位逐葉鍵合併（host 確定性）**：把 `_count_votes`/`_resolve_votes` 的
  逐葉鍵機制延伸到 rich sub_attrs——逐槽（如 `illustrate_reference.hair`、
  `sexual_desire_and_arousal.spontaneous_desire`）取值：多數唯一 → 定；
  平票 → 抽樣 tie-break；仍歧義 → 記 conflict（落點 canonical.json，
  沿用 `_identity_conflicts` 形狀）。開放散文值不做 exact-match 多數刪除——
  同槽多個不同散文值 → 全部保留進 conflict 記錄（不靜態刪少數，
  對齊 LLM-output-preservation 與既有 rule 6 精神）。
- R2 **LLM 職責裁減**：`vote_merge_character` 的 LLM 呼叫從「輸出完整 JSON 全量重做」
  改為「僅裁決 unresolved 葉鍵」；unresolved 為空 → **零 LLM**（純 host 合併）。
  輸出契約相應縮小（僅 unresolved 鍵的值 + 理由）。
- R3 **VOTE_MERGE_TERM 同機制**：術語欄位本為扁平（source/target/reading/type/note），
  確定性合併 + 衝突記錄；LLM 僅裁 unresolved。
- R4 **08-21 決策修訂**：`08-21-canonical-dealias-majority-vote/design.md` 的
  「rich 排除計票」條款標 `DEPRECATED`（附 Deprecated by 指向本任務），不刪歷史。
- R5 書級分析（ANALYZER sample）保持純基準；歸併只發生在回寫步驟
  （understanding.py reconcile），無架構挪動——現狀已如此，僅固化為契約寫進 spec。
- R6 既有守卫不破壞：digest 閘、`_prefer_known`（「不明」=absence）、
  `normalize_chapter_evidence` 三閘、conflicts 落點形狀（canonical.json["conflicts"]
  欄位 key/values/resolved/reason）。

## Acceptance Criteria

- [ ] AC1 單元：構造含 rich 衝突的章節證據（如 C杯 vs F杯、兩版散文 note）→
  merged 結果：同值槽=多數定值；異值槽=conflict 記錄含全部候選值+章序；
  無靜態刪除。`tests/test_canonical_vote.py`/`test_evidence_merge.py` 擴充綠。
- [ ] AC2 unresolved 為空的案例 → `vote_merge_character` 零 LLM 呼叫
  （fake provider 計數斷言）。
- [ ] AC3 unresolved 非空案例 → LLM 僅收到 unresolved 鍵（prompt 斷言：
  user 不含已 resolved 鍵的全量計票區塊，或含但 system 明令照抄——以 design 定案為準）。
- [ ] AC4 全 prepare 流程 fake 實跑：character.json 每槽值可追溯到章節證據或
  conflict 記錄（無 LLM 憑空重寫值）。
- [ ] AC5 `pytest tests/` 全綠；08-21 design.md 標記 DEPRECATED 完成。
- [ ] AC6 spec 增補 merge-by-subkey 契約（含散文值衝突保留規則）。

## Out of Scope

- `normalize_chapter_evidence` 三閘語義、逐章 prompt 文字（歸 C1）。
- 書級/逐章分析提示詞的樣式重構（歸 C1）。
- merge tier cheap→strong。
- VOTE_STYLE（同義簇歸併是 genuine LLM 工作，機制保留；僅按 C1 樣式順帶清理文字）。

## Open Questions

（無阻塞——rich 散文值的合併語義（同值多數/異值全保留+conflict）已定於 R1；
具體實作形狀在 design.md 定義後送審。）
