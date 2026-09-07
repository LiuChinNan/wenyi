# Glossary term-target picker/validator（repo 命令 prompt 整合）

## Goal

不是一次修一個名字：把選名能力做進 repo 命令的 prompt（非 `.opencode` skill），之後每一次 translation 與 glossary translation 自動跑——**全程不叫人**，照統一原則挑好名：**意義永遠優先於讀音**，並遵循目標語言命名慣例（zh-TW）。

觸發實例：`羽根田あやめ` 跨版本 target 漂移（綾目/彩芽/文惠/綾芽/亚夜/亞乃美），`あやめさん→綾目老師` 誤譯；`namegen` 珍稀度證據：`綾目` とても珍しい（不適合作人名），`彩芽/綾芽` ふつう，`菖蒲` 古典正字（あやめ=鳶尾花，意義優先即選它）。

## Confirmed Facts

- 寫入統一入口已存在：`validate_term_claim`（`trans_novel/glossary/store.py:691-714`）是 extractor/refiner/manual 三路徑統一 gate，終調 `validate_term_input`（`:655-689`，長度/控制字符/`validate_target_for_pair`）；任何 picker 必須掛在此契約下，不另開寫入口。[KNOWN]
- 技能先例：`glossary-audit`（`.opencode/skills/glossary-audit/SKILL.md`）= 純 Python 零 LLM + `rules.json`（per target-lang 資料）+ 審計→人工確認→冪等 `repair.py`；硬規則：禁止直接 `sqlite UPDATE`，寫入須主上批准。[KNOWN]
- 源文頻率：`羽根田あやめ` 全書源文僅 2 段（`ch2:176`、`ch12:404`），姓 `羽根田` 202 段；`character.json`/`canonical.json` 全名 0 命中。低頻全名是 picker 必須處理的常態，不是特例。[COMPUTED, HIGH]
- 注入側已有頻率閘：`recurring_terms(min_occurrences=2)`（`store.py:501-520`）；picker 輸出須與此閘相容（2 次剛好過線）。[KNOWN]

## Requirements（主上 09-07 定案）

- R0 抽取側無條件收錄：term/character extractor 對專有名詞（人名、機構名、招式名等）**無論出現幾次、無論是否虛構，一律進 glossary**。頻率閘（`recurring_terms min_occurrences=2`）只留在**注入側**（translator 注入裁剪），抽取側不設次數門檻、不設虛構過濾。
- R1 picker（B 權威式，三層，**無全域靜態表**）：①聯網查詢腳本 `lookup_names_ja.py` / `lookup_names_en.py`（web 搜命名站/字典並抽取候選，結果寫書級 cache；cache 命中後離線可重跑）。**呼叫順序是 Python 兩階段：第 1 階段 Python 聯網查+寫 cache，第 2 階段純渲染 prompt；prompt 模板內永不聯網、永不調查詢**；②表/cache 無命中→**組合生成**：拆讀音語素，按語義/字根選字拼裝（虛構機構名、招式名、外來轉寫武器名走音譯+意譯規則，作者自創無字典可查時只能這樣組）；③LLM 候選生產兜底。裁決序 = 查詢結果 > 組合規則 > LLM 候選。**選名鐵則：意義永遠優先於讀音**（あやめ選菖蒲不選音近字），並遵循 zh-TW 命名慣例（雙字名為主、吉祥字、敬稱 小姐/老師/先生配對）。
- R2 validator：`check(decision, target)`，`decision` 帶 per-book cache 證據（候選+語義標籤+讀音+出處+裁決理由），判 PASS/FLAG（讀音錯配如 文惠↔あやめ、珍稀生造如 綾目、簡繁混雜、敬稱誤配如 さん→老師）；無語義證據時只 FLAG `unverifiable_meaning`，不可裸判語義錯配。掛 `validate_term_claim` 後；FLAG 不擋寫入（B 式照寫），經 `RunStore.log_event` 記事件（禁 `log_llm_io`，禁 PII）。
- R3 掛載點是 repo 命令的 Python 調用處（analyzer/extractor/translator 先跑 lookup 再渲染 `prompts.py` 模板），**不是 `.opencode` skill，不是 prompt 模板內聯網**。translator + glossary 兩側都走同一套兩階段。
- R4 平時不叫人：正常路徑零人工；人工覆寫只當逃生艙（`canonical.json` manual 或一行 replacements），fine-tune 口徑。
- R5 張力聲明：R0 會漲 glossary 條數，與 `09-06-reduce-glossary-tokens`（降 input tokens）表面衝突——解法是分層：**抽取側全留、注入側照舊裁剪**，降本目標由注入側承擔，召回由抽取側承擔。
- R6 重觸發命令（主上 09-07 定案）：新命令 `glossary pick-names <epub> [--apply]`（不塞既有命令 option）。**預設 dry-run 只出報告；唯一 option 是 `--apply`**。book 參數走 `_runstore_for`（源檔路徑契約）。語義：對既有 glossary 全表重跑 lookup→cache→pick→validate，不重譯；`--apply` 經 `validate_term_claim` 收斂，**存量 ok 條目不靜默覆寫**（分歧記 conflict，manual 永遠贏）；純 Python 零 LLM。

## Acceptance Criteria

- [ ] `羽根田あやめ → 羽根田菖蒲`（古典正字，准教授氣質）+ `あやめさん → 菖蒲小姐` 可由 picker/validator 跑出（推薦或 FLAG 舊值），人工一批準即 repair。
- [ ] 舊錯值（綾目/文惠/綾芽/亚夜/亞乃美/綾目老師）全被 validator FLAG，理由可讀；無證據者只 FLAG `unverifiable_meaning`。
- [ ] R0/token 分層不斷言：量測樣本書每章注入條數/token，證明注入側未膨脹（`recurring_terms` 裁 extractor prompt、`terms_in` 裁 translator 章快照，兩處皆不動）。
- [ ] `uv run ruff check` + 相關 pytest 綠；換書換語向只改 cache/URL 模板不改 picker 主體。
- [ ] `glossary pick-names` 無 `--apply` 時零寫入（dry-run 報告）；`--apply` 後羽根田一家收斂且 manual/既有 ok 語義不破。

## Out of Scope

- 全書既有術語一次性大回填（先樣本：羽根田一家）。
- DB schema 變更；`validate_term_input` 現有契約放寬。
- 為 picker 專門寫 LLM prompt 單測（調度硬約束：prompt 靠既有迴歸守衛）。

## Decisions

- Q1 DECIDED（2026-09-07 主上）：B 權威式。管線自動定稿免人工逐條確認；人工覆寫走 R4 簡易通道（canonical manual / 一行 replacements）。理由：非出版社自用，寧要「一致地錯再一批修」，不要逐條點頭。
