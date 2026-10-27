# Implement：glossary 約束分級第一刀

_ordered checklist；每步附驗證；實作前 dispatch 帶 `Active task: .trellis/tasks/10-28-glossary-binding-tier`_

_執行記錄（2026-10-28）：Lane A/B/C 由 trellis-implement（ses_e8196cc28）完成，175 targeted tests 綠＋ruff  clean；既有断言皆 substring 型、免改即綠（PRD 預估的斷言改寫未發生）。範圍偏差記錄見 PRD「範圍備註」。D3 渲染抽樣：rigid/anchor 兩段與存量 note 注入行為已目視確認。_

## Lane A — 確定性邏輯（store.py）

- [ ] A1 `store.py`：新增 `TERM_TYPE_RIGID_SET` + `binding_of()`（緊鄰 `TERM_TYPE_PRIMARY_ORDER`，復用既有型別常量，不寫第二份字面清單处處理 `"LOC"`/`"SETTING"` 等無常量項時沿用既有序列風格）。
- [ ] A2 `tests/test_glossary.py`：補 `binding_of` 測試（rigid 10 型 / anchor 其餘全列 / legacy 四型 / 未知值落 anchor）。
- 驗證：`uv run pytest tests/test_glossary.py -q`

## Lane B — 渲染分級（prompts.py render_glossary）

- [ ] B1 段標常量（置 prompts.py，無 `$` 佔位）。
- [ ] B2 `render_glossary`：先 rigid 後 anchor 分兩段；空段不輸出標題；去重/行格式/`note_max_len`/空集佔位不動（去重跨段仍按首現 binding 歸段）。
- [ ] B3 同批更新断言：`tests/test_glossary.py:580-668`、`tests/test_glossary_agents.py:1410-1441`、`tests/test_consistency_budget.py:151` 相關預期。
- 驗證：`uv run pytest tests/test_glossary.py tests/test_glossary_agents.py tests/test_consistency_budget.py tests/test_translator_prefix_filter.py -q`
- Review gate：人工 diff 確認渲染函數 diff ≤ 分級所需（無順手重構）。

## Lane C — 規則文字（prompts.py 兩處常量/模板）

- [ ] C1 `TARGET_ZH_TW_RULE:57` 第 2 句按 design 契約 3 改寫；同步 `tests/test_newfeatures.py:293`（【目標語契約】標頭断言不動，必要時補第 2 句子串断言於既有測試內，不開新檔）。
- [ ] C2 `GLOSSARY_EXTRACTOR_SYSTEM:1190` note 規格：刪「或统一理由」＋追加樣板禁令句；若既有測試斷言引用該子串則同批改。
- 驗證：`uv run pytest tests/test_newfeatures.py tests/test_glossary_agents.py -q` ＋ `grep -c "统一理由" trans_novel/agents/prompts.py` → 0。

## Lane D — 全量對帳（reconcile 後，僅一次）

- [ ] D1 `uv run pytest -q`（全套）
- [ ] D2 `uv run ruff check trans_novel tests`
- [ ] D3 抽樣 diff 目視：渲染一份真實主庫前 20 條的 `render_glossary` 輸出（sqlite3 + `uv run python -c …`），確認分段正確、無重複行。
- [ ] D4（選做，需主上准許 LLM 成本）：good_v13 基線重跑 1–2 批取樣比對（PRD A5）。

## 完成與收尾

- 全綠後寫 `./git_commit_msg` 草稿（不 commit，待主上批准）。
- Spec 更新候選（3.3）：`glossary-guidelines.md` 增 binding SSOT 條目；`prompts-conventions.md` 增「分級語義走渲染段標，不走散文複製」慣例。

## Rollback

- 任一 Lane 驗證失敗且 2 次修復未果 → `git diff` 存 patch 至本任務目錄，回報主上裁示；禁止 `checkout --`/`reset --hard` 未經批准。
