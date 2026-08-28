# 修復語言對鍵正規化與書級雙語政策位置

## 背景與實測證據（2026-08-28 除錯）

書 `state/全人類が…_All/`（manifest `target_lang="zh_TW"`，底線）v6 重跑後
`analysis.json` 書級 scope（tone/narration/pacing/register/dialogue_style/rhetoric/
content_rating/genre）與大量 terms/characters 欄位仍為日文。根因兩個，皆已實測重現：

1. **語言對鍵錯位（底線 vs 連字號）**：
   - `analyzer.py:613` 組 `pair=f"{self.src}->{self.tgt}"` = `"ja->zh_TW"`；
     `LANGUAGE_PAIR_RULES`（`glossary/store.py:125-128`）只有 `"ja->zh-TW"`、
     `"ja->zh"` 兩把鑰匙 → `rules=None` → `validate_target_for_pair` 一律放行。
     實測：`normalize_chapter_evidence(ch6_src, {terms:[木漏れ日→木漏れ日（樹蔭光）]}, pair='ja->zh_TW')`
     terms_out=1（放行）；`pair='ja->zh'`／`'ja->zh-TW'` terms_out=0（拒收）。
     後果：v6 已完成 11 章中 31/235 條 term target 含假名全數過閘。
   - `prompts.py:1041` `_target_rules_text` 同樣 `get(f"{src}->{tgt}")` = None →
     渲染成 fallback「本语言对暂无额外禁用规则」→ **【target 硬规】kana 禁令
     從未注入任何 analyzer prompt**（實測 render 無「不得含日文假名」）。
   - `GlossaryStore.__init__` 預設 `pair="ja->zh-TW"`（寫死連字號）所以 store 側
     僥倖正常——glossary.db 0 條日文 target 可佐證。
2. **雙語政策位置無效**：`_ANALYZER_BILINGUAL_POLICY`（abba020）只存在於
   `ANALYZER_USER` 尾端（經 `_ANALYZER_FILL_RULE`，在 ~8KB 日文樣章**之後**）；
   `ANALYZER_SYSTEM`（僅 3129 字、模型高注意力位置）沒有。Qwen3.5-27B 被
   日文主導輸入帶走，書級 scope 全日文。非 info overload（system 才 3129 字）。

## 主上約束（最高優先）

- **禁止 over-fit 特定語言對**：不得新增 `"ja->zh_TW"` 這類寫死鑰匙；須做
  **通用鍵正規化**（大小寫/底線不敏感），任何語言對（含未來 en->fr 等）皆正確。
- **prompt 文字一律用 `$src_label`/`$tgt_label` 占位符**，新寫/改寫的約束文本
  不得硬編碼「日文」「台灣繁體中文」等具體語言名（沿用 08-24 PRD R1 規則）。

## Requirements

- R1（通用鍵正規化）：`glossary/store.py` 新增模組級查詢函式
  `get_pair_rules(pair) -> LanguagePairRules | None`，正規化雙方鍵
  （`.strip().lower().replace("_", "-")` 後比對）；無規則資料的對回傳 None。
  全部 `LANGUAGE_PAIR_RULES.get(...)` 呼叫點改用它：
  `analyzer.py:467`、`prompts.py:1041`、`cli.py:2742`、
  `store.py:186`、`store.py:560`、`store.py:668`、`store.py:794`。
  `LANGUAGE_PAIR_RULES` dict 本身與資料不動（SSOT）。
- R2（政策上移）：`ANALYZER_SYSTEM`（prompts.py:505-523 組裝處）串接
  `_ANALYZER_BILINGUAL_POLICY`（常數已存在、已用占位符，一字不改重用）。
  `ANALYZER_USER` 尾端既有位置保留（不刪，雙保險）。
- R3（rules 文本去硬編碼）：`_target_rules_text` 產生的禁令行改以占位符/標籤
  映射表述（如「不得殘留 $src_label 假名/原文字元」「target 须为纯 $tgt_label 譯法」）；
  語言名一律經 render() 同款 src/tgt→label 映射取得，不得寫死「日文」「台灣繁體中文」。
  注意 string.Template 單趟替換：`$target_rules` 的替換值內若含 `$tgt_label`
  不會被二次展開，須在生成時就代入已解析的 label。
- R4（守 LLM 輸出保護原則）：不新增長度丟棄、不改 `normalize_chapter_evidence`
  的三閘語義（source 命中/控制字符/schema 白名單）；本修復只讓既有 target
  語言閘「真的生效」，不改丟棄行為本身。

## 不做什麼

- 不新增 `"ja->zh_TW"` 寫死鑰匙；不動 `LANGUAGE_PAIR_RULES` 資料。
- 不做逐章 known_context 瘦身／prompt 縮減（另案）。
- 不做 scope 欄位行內語言標註（prompts.py schema 逐欄加註，另案待主上點頭）。
- 不批量重跑 state／不清 chapter_analysis（操作步驟，修復落地後另行執行）。
- 不動 glossary SSOT 鍵、不動 extractor/reviewer 行為。

## 驗收標準（可觀測）

- V1 閘生效重現修復：`uv run python -c` 呼叫
  `normalize_chapter_evidence(ch6_src, {'terms':[木漏れ日→木漏れ日（樹蔭光）…]}, pair='ja->zh_TW')`
  → terms_out=0（原本 1）。
- V2 通用性：`get_pair_rules("ja->zh_TW") == get_pair_rules("ja->zh-TW") ==
  get_pair_rules("JA->zh_tw")`（皆非 None 且同一物件）；`get_pair_rules("en->fr")`
  為 None 且不拋錯；`get_pair_rules(None)` 為 None。
- V3 prompt 渲染：`prompts.render("analyzer_system", src="ja", tgt="zh_TW")` 含
  「雙語填寫政策」且含 target 硬规實文（含 kana 禁令語句），不含 fallback
  「本语言对暂无额外禁用规则」；渲染結果無殘留 `$` 占位符；
  `prompts.render("analyzer_chapter_system", …)` 同樣通過。
- V4 無 over-fit：`grep -rn "ja->zh_TW" trans_novel/` 無新增寫死鍵；
  新寫/改寫 prompt 文本 grep 無硬編碼「日文」「台灣繁體中文」（既有未觸碰行除外）。
- V5 `uv run ruff check .` 通過；`uv run pytest tests/ -k "glossary or prompts or analyzer"` 全綠。

## 落地後操作（不在本任務 code 範圍，記錄用）

v6 進行中 process 載舊 code；修復合入後須：停掉或等跑完 → 清 ch2-15
`meta.chapter_analysis`（冪等會跳過已完成章）→ 重跑 prepare 抽樣+逐章分析 →
複查 analysis.json 語言。
