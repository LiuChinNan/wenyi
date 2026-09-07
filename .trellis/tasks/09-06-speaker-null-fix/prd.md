# speaker null 迴歸修復

## Goal

修「可歸屬人物對話」的 attribution quality（recall + precision），不是壓全域 null 率。null 含合法非人物/旁白（`trans_novel/agents/dialog_attribution.py:205-227`，`prompts-conventions.md:251-259`），raw null 率只當監控值。

## Shape Contract（主上 0906 口徑 vs 現況）

- 主上口徑：無引號原文 → 不帶 speaker key；有引號原文 → 必帶 key（null 表未解）。
- code 現況（`dialog_attribution.py:30-46,198-201,224-232`）：候選集 = JA「」/『』/行首──/――；候選必寫 key（含 null），非候選不寫。
- 全書實測（`state/全人類…_All/chapters/ch*.json`，6541 段）：null+JA引號 637、null+行首── 2（ch2:13/14，repr 確認 `──` 前綴）、null+真無引號 **0**；有引號無 key **0**。
- 灰區（ quoted 但非對話，現行全帶 null key，違反主上口徑）：
  - 術語引用：ch2:7「服を食う」、ch2:132「服食ウイルス」、ch2:60『…』みたいモノローグ引用——prompt 規則 4 明令判 null（舉的正是 ch2:7 例）。
  - 廣播/旁白續段：ch2:13/14（──前綴，規則 3 令降 conf 不猜）→ null + 0.8 unresolved。
  - 這些是形狀違例（按主上口徑），不是 recall 問題；與真未解對話（ch2:67/71/78/89 等）須分開計。

## Confirmed Facts（實證，不重議）

- tracked diff 空：`git diff --stat` 無輸出；本地 6 改動全是 untracked task dirs。
- 新單檔日誌僅最新書有：`state/全人類…_All/llm_request_logs.jsonl`（1920行=960對）；舊目錄仍雙檔。
- DialogAttributor：3019 attributions，437 null（14.5%）；落盤 chapters：6541 段，3035 有 speaker key，639 null + 645 unresolved（21%）。
- false-null 實例：`chapters/ch10.json:62-126`（OL 發話 auto，接續「俺」回覆 null/unresolved，預期`波多江`）。
- 誤配實例：`llm_request_logs.jsonl:209-210` 主角回覆誤判`大海渡幸代`——「少 null」單指標會獎勵亂猜。
- load-bearing 鏈：`translator.py:109-124` 只收非 null 且非 unresolved/mixed speaker 進 rich/lock；`translation.py:443-456` 直餵 meta。
- 舊 state 不自修：任一段 `auto/confirmed` 即整章跳過 attribution（`understanding.py:508-543`，尤其 `:530-533`）。

## Requirements（草案，待主上確認）

- R1 固定 replay 樣本 + 人工標註：至少納入 ch10 交替對話（seg 5、7→`波多江`，相鄰 OL→`ＯＬさん`不漂移；合法廣播/旁白 null 不變）。
- R2 只對「有引號原文段」量 recall/precision（混淆矩陣）；分母 = 引用段（全書 3035），不是全段。基線：引用 recall 2396/3035（79%），coverage（引用段有 key）3035/3035（100%，回歸守衛）；raw null 率僅監控，不當驗收閾值。
- R3 修 attribution 候選集/輸出約束（章/場景候選集優先於全書白名單）；不拆「null 不套強規則」安全契約（`dialog_attribution.py:205-227`）。
- R4 舊 state 重算/失效策略：attribution version invalidation 或明確重算路徑，否則修復落不到現存書。
- R5 不退化：不可因降 null 放寬白名單、回灌全角色 rich；reviewer/polisher 注入不動。

## Acceptance Criteria

- [ ] 形狀零退化：引用段 coverage（有 speaker key）維持 3035/3035；無引號段永不帶 key（腳本斷言，`_is_candidate` 口徑）。
- [ ] 引用 recall 提升：基線 2396/3035（79%），目標待 Q1 定；固定樣本 ch10 seg 5、7 為`波多江`；相鄰 OL 仍`ＯＬさん`；合法 null 不變。
- [ ] 混淆矩陣：可歸屬人物對話 recall/precision 同時改善，零新增誤配（含`大海渡幸代`類）。
- [ ] 重算驗證：舊書觸發重算（或失效後重跑），不被 `understanding.py:530-533` 跳過。
- [ ] `uv run ruff check .` + dialog/attribution 相關 pytest 綠；無 prompt 專門單測（調度硬約束）。

## Out of Scope

- 全域 null 率壓到某數字（拒絕 Goodhart）。
- reviewer/polisher 注入行為變更；analyzer schema 變更（三態 schema 待本任務證偽後另議）。
- 全書既有術語回填。

## Decisions

- 方案 A 定案（2026-09-07 主上）：灰區（術語引用/標題/第一人稱敘事）由 LLM 端省略——prompt 規則 4 改「列 `non_dialog`、不入 `attributions`」；host 遇 `non_dialog` 跳寫三鍵並清除舊 key（`dialog_attribution.py` `_ask_attributions` 回傳 tuple + `non_dialog` 集合，`attribute_chapter` 跳寫）。缺條（規則 5 省略/失敗/截斷）沿用 null + unresolved 回退，不靜默丟失。`non_dialog` 只收候選段號（結構性反捏造，雙層過濾）。
- 落地：`prompts.py:1122-1127`（規則 4 + 輸出格式）、`dialog_attribution.py:62-90,130-160,199-235`；測試 `test_non_dialog_skips_meta_write_and_clears_stale_keys` + `test_zh_quotes_are_candidates`（`tests/test_dialog_prefill.py`）；ruff + 28 pytest 綠。
- Q2 未決：舊書重算策略（`understanding.py:530-531` 任一段 auto 即整章跳過，舊 null key 留存）——修復不落現存書，需另議 version invalidation 或重跑。

## Open Questions

- Q1：固定樣本多大（先 ch10 一章，還是加 ch6/11/14/15）？推薦：先 ch10 垂直切片，綠了再擴。
- Q3 DECIDED（2026-09-07 主上指示）：中文引號纳入候選。`_JA_QUOTE_RE` → `_QUOTE_RE`（`dialog_attribution.py:30-33`），字符集「」/『』 + “”(U+201C/D) + ‘’(U+2018/9)；`src` 閘不動（en/zh 來源書仍休眠）。prompt 規則 3 本就寫「中文 "" 視同「」」，本次是 code 追齊 prompt。測試：`test_zh_quotes_are_candidates`（`tests/test_dialog_prefill.py`）；ruff + 27 pytest 綠。
