# 01: analyzer 吐 pragmatics（REWORK speech→pragmatics）

**What to build:** 單章 analyze 即產角色 `pragmatics` 7 欄扁平結構（tenor/deixis/stance/act/modality/register/target_voice，全字串），舊 `speech={jishou,keigo,habits}` 不再產出、不讀、不轉；捏造 source 拒收，舊欄零動。

**Blocked by:** None (can start immediately).

**Status:** done (tre-1: pragmatics 7欄 analyzer/prompt/tests；16 analyzer tests passed, 69 focused tests passed, ruff clean)

- [x] `pragmatics` 7 欄經三閘（source 命中章源文／無控制符／白名單）落盤；禁 `jishou/keigo/habits` 作 schema 主欄（source markers 僅作欄位文字內證據）
- [x] 書級 MAJOR VOTING 收斂 pragmatics（多數→抽樣 tie-break→LLM 裁決）；`note` 同款 rich 策略；不因長度丟欄（LLM 輸出保護）
- [x] `target_voice` 用 `$tgt_label` 寫可執行生成規約；不得另建 `keigo -> 中文規則` 硬編映射表（禁第二 SSOT）；刪 `SPEECH_RULE` 硬編對照表
- [x] glossary 無代名詞/敬語主條新增（audit 零污染）
- [x] 舊 `tests/test_analyzer_speech.py` 按新 schema 重寫（禁止 prompt 新增專門單元測試；只改既有迴歸斷言）；`uv run pytest tests/test_analyzer_speech.py -q` 綠
