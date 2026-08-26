# PRD：glossary-review v2 + glossary-merge 合併命令

## 為什麼

主上三項指示（2026-08-25）：
1. `glossary-review` 吃 refine 的 persona/prompt 風格（教授/R-18 編輯/術語研究員
   + 第一性原則/對抗性審查，見 prompts.py:821 GLOSSARY_REFINE_SYSTEM）。
2. review 對 noise 條目附帶 refine 建議——不只說「是噪音」，還說「併入誰」。
3. 新命令把候選術語（同實體的變體：波多江/波多江秀一、静音/柙木静音等）
   合併為單一紮實條目。實測 DB 衝突熱點：チ×ポ(41)、静音(27)、与野(24)。

## 做什麼

### 1+2. glossary-review v2

- System prompt 前置 refine persona 段（語用學教授 + R-18 編輯 + 第一性原則/
  對抗性審查/思維鍊），保留現有噪音判定維度與 keep 預設。
- 輸出協議每條增加**可選**欄位：
  - `"merge_into": "<既有條目 source>"`——verdict=noise 且噪音原因是
    「與既有條目重複」時必填；merge_into 必須命中同一批內的其它條目 source，
    否則丟棄該欄位並記 dropped。
  - `"suggested_target": "<更好的譯法>"`——可選；verdict=noise 且建議改寫而非
    併入時給。
- 報告 JSON 與 `--apply` 行為沿用；merge_into 不影響 apply（apply 仍只 retire）。

### 3. 新命令 `glossary-merge INPUT`

兩階段合併，預設 dry-run：

- **階段一（零 LLM、確定性預分組）**：
  - 子串包含：source A 是 source B 的子串（NFKC casefold 正規化後）
    → 候選組（波多江 ⊂ 波多江秀一）。
  - 共享別名 / 相同 target。
- **階段二（LLM 裁決，refine persona）**：對每個候選組送 LLM，輸出：
  ```json
  {"merges":[{"canonical":"<組內某 source>","members":["<其餘 source>",...],
    "target":"<合併後推薦譯法>","reading":"","aliases":[...],
    "note":"統一理由","complete":true}]}
  ```
  校驗：canonical/members 都必須命中該組實際 source；成員不得重複；
  canonical 不得出現在 members。違者整組丟棄並記錄原因。
- **dry-run 報告**：落到 `<run_dir>/glossary_merge/<timestamp>.json`
  （逐組 canonical/members/target/aliases/note/reason），不改庫。
- **`--apply`**：對每個通過校驗的組——
  1. canonical 條目吸收 members 的獨有 aliases/reading/note（append 別名、
     note 併接；canonical 的 target 是否改用 LLM 建議走 conflict 機制：
     不同則記 term_conflicts 不直接覆寫）。
  2. members 全部 `status='retired'`，note 追加 `merged→<canonical>`。
  3. 不物理 DELETE。

### Store 新增

- `GlossaryStore.merge_absorb(canonical_source, aliases, reading, note_append)`
  或等價方法：讀 canonical → 併接 → 寫回；與 `retire_term` 同事務風格。

## 不做什麼

- 不物理刪除任何條目。
- 不讓 LLM 直接改 PK；canonical 只能從既有 source 中選。
- `all_terms()` 排除 retired 仍屬後續任務。
- 不動 translator/reviewer 注入側。

## 驗收

1. 單元測試（fake provider）：
   - review v2：noise+merge_into 命中批內條目 → 報告含 merge_into；
     merge_into 指向批外 → 欄位被丟棄且記錄。
   - merge 預分組：「波多江」「波多江秀一」入同組（純 Python 可測）。
   - merge dry-run：報告落盤、DB 不變；`--apply`：canonical 吸收別名、
     members retired 且 note 含 merged→；target 衝突記 term_conflicts。
   - LLM 輸出非法組（canonical∉組）→ 整組丟棄不落庫。
2. `uv run pytest tests/test_glossary_agents.py -q` 全綠；全套件無退化；
   ruff 通過。
3. 對真實 state 目錄各跑一次 dry-run，人工抽查。
