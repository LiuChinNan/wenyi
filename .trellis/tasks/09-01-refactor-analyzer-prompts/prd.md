# 重構 Analyzer 分析提示詞與歸併架構（parent）

> 本任務為 parent：持有需求源、任務地圖、跨子任務驗收。實作在兩個 child 進行。

## Goal

把 prepare 管線的「分析 → 回寫書級」提示詞與歸併機制從「事故補丁沉積層」重構為
主上指定的清晰架構。兩個可獨立驗收的 child：

| child | 任務 | 目錄 |
|-------|------|------|
| C1 | 分析提示詞重構（書級+逐章） | `09-01-analyzer-prompt-refactor` |
| C2 | 歸併機制重構：merge by subkey | `09-01-subkey-merge-refactor` |

## 主上決策（2026-09-01，已定案）

1. **Q1=A**：共享 persona 常數 `_ANALYZER_IDENTITY` 全 analyzer 族歸一清理；
   範圍外模板 rendered 輸出允許隨 identity 變更（逐章重算已不可避免，零增量成本）。
2. **Prompt 骨架風格（主上樣式）**：
   `{PERSONA_TITLES}, {SKILLS} to do {ACTION} with {RULES}`
   ——persona 頭銜列舉與技能列舉是主上風格，**保留**；結構化為四段。
3. **RULES 寫法**：guide word + 例詞；**禁止事故補丁語**（如「舊巢狀寫法亦接受」、
   「不得从【已累积知识】搬入」式補丁措辭——行為規則保留但改寫為第一性原則句+例）。
4. **prepare 流程目標架構**：
   1. 書級分析（from empty）＝純基準分析；
   2. 逐章分析 → **merge by subkey** 回寫書級；
   merge/voting 不屬書級分析本體；現行 merge 對 rich 欄位無子鍵合併（實證，
   research §5b）→ C2 修訂。

## 背景事實（已確認）

- prompt SSOT=`trans_novel/agents/prompts.py`；audit 實測書級 system 4289 字、
  逐章 4901 字（schema ~2.5k）、雙語政策雙端全文重複。
- 病灶 A1–A6 與歸併機制事實：`research/prompt-review-findings.md`（§2/§5/§5b）。
- rich 欄位排除 host 計票 = 08-21-canonical-dealias-majority-vote/design.md 決策；
  C2 修訂時該條款標 DEPRECATED（不刪歷史）。
- 指紋契約：prompt 一改 → 逐章分析全失效重算（understanding.py:96-99）——兩個
  child 都接受；驗證重跑放在最後一次，避免雙重重算。

## 跨子任務驗收（parent 級）

- [ ] C1+C2 完成後，fake provider 全 prepare 流程實跑 1 書（≥2 章）：
  書級 analysis.json 鍵契約不變；character.json 由 subkey 合併產出且
  conflicts 落點正確；audit 新 prompt 符合四段骨架。
- [ ] 全測試套件綠（pytest tests/）。
- [ ] spec `prompts-conventions.md` 增補：四段骨架約定 + merge-by-subkey 修訂記錄
  （含 08-21 決策 DEPRECATED 標記）。
- [ ] 指紋失效重算只發生一次（C1+C2 合併後單次驗證 run）。

## Out of Scope

- VOTE_MERGE_CHARACTER 的 terms schema/conflicts 命名/責任邊界/rule 5 雙格式——
  歸 C2。
- CANONICALIZE 示例錯誤、`$speech_marks_rule` render 預設——後續 task。
- merge tier cheap→strong 行為變更。
- `normalize_chapter_evidence` 三閘語義變更（C2 僅延伸合併，不動准入閘）。
- （修訂 2026-09-01）CHAPTER_DIGEST :999 重複已批准由 C1 順手修（C1 prd R1b）。

## Open Questions

（無阻塞項——Q1 已定案 A；C2 的 rich 子鍵合併語義在 C2 design.md 內定義並送審。）
