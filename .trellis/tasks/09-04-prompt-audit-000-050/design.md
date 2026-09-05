# Design: prompt block-level dedup (000-050, translator/reviewer/polisher)

## 邊界

- 只改 `trans_novel/agents/prompts.py` 模板文本; 不動管線行為、JSON key 語義、對齊契約。
- 證據源雙軌: SSOT 模板 (行號錨點) + `merged/llm_pairs_000~050` 實例; 無實例主張標 `[GUESS]` 不採納。

## 各 type 模板錨點 (exp-1)

- Translator: SYSTEM 101-126, USER 128-151。共享注入 `render() 1142-1167` (`lang_guidance/punct_rule/pragmatic/ja_pragmatic`)。
- Reviewer: SYSTEM 153-169, USER 171-180; Agent 198-239 (+tools 182-196); Arbiter 256-279; Fixer 288-306。
- Polisher: SYSTEM 342-353, EXPAND 370-391, DRILL 408-419。
- 共享塊: persona 首句 (各模板首行)、`第一性原則、對抗性審查、思維鍊推理` (102/154/199/…)、`_TERM_TYPE_GUIDE 480-509`、`PRAGMATIC 38-58`、`JA_PRAGMATIC 61-77`、`PUNCT 27-35`。

## 候選 stance (按 block, 非逐詞)

1. **跨調用重複 system 前綴下沉**: persona + method triplet 每 call 全量重發; stance 選項: (a) 壓成一句 role 宣告 (b) 維持 (證據不足不動)。`geju` 開方向, `goudi` 收斂最小可行。
2. **單次調用 dummy output schema 刪除**: 僅刪「要求輸出但下游無消費者」的 schema 字段; 需 code grep 確認無消費者 (sample 內無 ≠ 全局無)。
3. **USER 參考塊裁決**: `【全书概览/前文译文/注释参考】`每批全量貼; stance: 截斷餵 LLM 的 INPUT 側允許 (不違 LLM-OUTPUT-PRESERVATION), 但須保對齊所需上下文。
4. **Reviewer 回執/完整性字段**: `reviewed_segments/complete` 是契約 (C1), 不動; 只審 `detail/suggestion` 冗餘描述。

## 兼容與回滾

- JSON 輸出形狀變更 = 破壞性; dummy 字段刪除前必須全仓 grep 消費點。
- 回滾: prompt 純文本, `git diff` 即回滾點; 分 type 獨立 patch, translator 先行驗證後再推後續。

## Trade-off

- 壓 persona/method 短語省 input 明顯, 風險低 (role 宣告弱) → 優先。
- 動 USER 上下文窗口省量大但傷質量 → goudi 收斂為「截斷策略」而非刪除, 本 task 可選做。
