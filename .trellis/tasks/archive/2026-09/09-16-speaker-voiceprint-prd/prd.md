# Speaker attribution voiceprint PRD

## Goal

以實測證據裁決說話人歸屬輸入：維持 names-only，或晉級 voiceprint-subset。本任務只產出可審 PRD，不改碼、不進實作（不跑 `task.py start`）。

## Problem（有證據，round-2 修訂）

- raw X-NER 已隱式傳入，但 attribution system 未消費 attrs schema：`batch_text` 傳 `seg.eff`（`dialog_attribution.py:113-114`），`DIALOG_ATTRIBUTION_SYSTEM` 未定義 X-NER 屬性語義（`prompts.py:1127-1141`）。實測 sample state：436 attribution requests、3,010 X-NER（`type` 3,010、`gender` 3,010、`alias-to` 2,857；shape 以 `(type,gender,alias-to)` 為主）。
- prompt/host 身份口徑分裂：prompt 限 `source`（`prompts.py:1132`），host 接受 `source+aliases`（`dialog_attribution.py:49-59,241-243`）；`prompts.py:1357-1363` 與 `speech_qa.py:34-40` 這兩個 consumer 只按 `source/target` 查找。
- 樣本狀態：`state/…_All/chapters/ch19.json:3946-3977` 257 `波多江秀一/0.75/auto`、258 `柊木静音/0.85/auto`；`:3979-3991` 259 無 `speaker/conf/status`（非候選敘事，host 不寫入，`dialog_attribution.py:190-224`）；此 slice 只能做回歸。
- 成本實測：19 角色全 nonvisual JSON 15,030 chars + digest 131 + synopsis 373 + X-NER block 1,187，maximal 增量約 16,603 chars（該 batch 本文僅 1,791 chars）`[COMPUTED·HIGH]`；字元≠token，須以實際 `prompt_tokens` 驗證 `[INFERRED·LOW]`。

## Requirements（用戶指令 D1–D4 為硬約束）

- R1（稽核性）：payload audit = state revision + template/model/sampling hash + raw `eff` + 動態 X-NER attrs block；batch 邊界取運行時生效值（40 段上限 `dialog_attribution.py:25-28`，運行時讀取 `:199-202`；預設 1800 `config.py:66-69`，可配置）。一律用 state 限定全路徑。
- R2（證偽門）：human gold ≥20 候選段（必覆蓋 `alias-to` 有/無、稱號/別名、純呻吟、quoted non-dialog、leading-dash；抽樣法/標註人/裁決/gold schema 開跑前寫死），A（現行）vs B（maximal）對比；非確定 sampling 每條件 ≥3 次。
- R3（輸出契約）：LLM speaker 輸出只許 canonical `source`；aliases 與 X-NER `alias-to` 僅為輸入 identity evidence，不作輸出。
- R4（maximal 載荷）：角色全 record 原樣序列化，僅切除 `illustrate_reference`（唯一純視覺 subtree）；`sexual_*`、`target_voice`、`register`、`first_chapter`、`note`、`pragmatics` 七欄全留（D3：未證不需要者一律 pass in）。X-NER `attrs` 原樣保留實際全部屬性（禁硬編碼白名單；缺失即缺失，不補 null）+ 本章 `source_digest`（`synopsis.py:3-5`）+ 書級 `book_synopsis`。
- R5（成本與 overflow）：實測 prompt-token gate（口徑 `llm/base.py:53-55`、`llm/usage.py:49-62`）+ mandatory-payload preflight；overflow 只許拆小 batch（每候選段自身必留），禁靜默回退 names-only；mandatory metadata + 單候選段仍超 budget 則中止該批並記錄 chars/tokens。
- R6：D2 full nonvisual character context + D4 digest/synopsis 為 mandatory；舊「full-rich 不列路線」已刪。

## Two-pass flow（用戶確認，用藥指南）

- Pass 1：raw text 無 X-NER 跑 auto；角色表已有但 alias 可能錯。xner_block 回「無 X-NER 標註」fallback（`dialog_attribution.py:149-150`），不崩；判據只剩 roster+digest+synopsis+batch_text。
- Pass 2：人工補 X-NER + 修正 alias 鏈後重跑。指紋 = eff 文本 + 角色表（source+aliases）（`understanding.py:575-581`），任一變即重跑（`:588-590`）；auto 段可被覆寫，confirmed/mixed 鎖定（段級守衛）。
- 風險記存：Pass 1 錯 alias 仍在白名單內，模型可能輸出錯名（輸出契約要求 canonical source，但 host 仍接受 alias）；Pass 2 重跑自動糾正未鎖定段，人工 confirmed 的錯歸屬不碰——確認前須審。
- A/B gold 須覆蓋兩形：無 X-NER 批 + 有 X-NER 批。

## Acceptance Criteria

- [ ] PRD 內每個有證據主張具 file:line；無證據者標 `[INFERRED]/[GUESS]`，不參與決策。
- [ ] B payload 定義完備：字段、序列化、候選順序、空值規則、digest/synopsis presence、動態 X-NER attrs 保真、14-key-minus-visual roster。
- [ ] A/B 指標：分母寫死的 correct-auto 率、wrong-auto 數、false-unresolved、canonical/alias 違約、non-dialog 誤寫、p50/p95 prompt_tokens、overflow/retry。
- [ ] B fail-stop：任一新增 wrong-auto，或超 budget 且未修正 A 的真實 wrong-auto，則停發並回報用戶（D1–D4 下不可自動改回 A，待明示放寬）。
- [ ] 用戶親審通過；本任務到此 STOP（不跑 `task.py start`）。

## Notes

- Keep `prd.md` focused on requirements, constraints, and acceptance criteria.
- Lightweight tasks can remain PRD-only.
- For complex tasks, add `design.md` for technical design and `implement.md` for execution planning before `task.py start`.
