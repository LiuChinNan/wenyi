# 分析提示詞重構（書級+逐章）

> parent：`09-01-refactor-analyzer-prompts`。證據：parent `research/prompt-review-findings.md`。

## Goal

把 `ANALYZER_SYSTEM`/`ANALYZER_USER`（書級樣章分析）與 `ANALYZER_CHAPTER_SYSTEM`/
`ANALYZER_CHAPTER_USER`（逐章證據）重構為主上樣式的四段骨架，消除 A1–A6 病灶。
**不改輸出 JSON 契約、不刪任何欄位。**

## 主上樣式契約（骨架，2026-09-01 定案）

```
你是{PERSONA_TITLES}，具{SKILLS}，{ACTION}，遵循{RULES}
```

- **PERSONA_TITLES**（定案）：`守序中立陣營的性社會學教授、兩性心理學教授、
  資深R-18文學編輯、R-18小說翻譯項目前期分析師`——光桿「教授」刪（職能由
  SKILLS 子句接管）、「小说」改「小說」、「守序中立陣營」保留（主上風格）。
- **SKILLS**（定案）：`精通現代$src_label語用學、現代$tgt_label語用學、認知語言學、
  詞彙語義學、「$src_label vs $tgt_label對比語言學」、翻譯學、$tgt_label文學語感、
  Sexual Script Theory`——「精通」×2 併一；佔位符保留（任意 src/tgt 成立）。
- **ACTION**：凍結不動（含「用第一性原則、對抗性審查、思維鍊推理來…」咒語）。
- **RULES**：編號塊，每條 = guide word + 例詞；**禁事故補丁語**（行為規則保留，
  措辭改寫為第一性原則句+例）。
- **OUTPUT**：純 JSON 骨架（欄位短提示），規則全部在 RULES 塊，不塞進 JSON 字串值。

## Requirements

- R1 修 A1–A6（parent research §2）：schema/規則分離、術語收錄三層→單鏈
  （裁決需求 > 白名單 > 黑名單，顯式優先序一句話）、fill rule 矛盾修訂
  （刪「每一欄都要填」→「有據則填，無據不填」）、簡繁統一繁體、
  schema 拆 `_CHARACTER_FIELDS_SCHEMA`+`_TERM_FIELDS_SCHEMA`（僅分析模板用新版；
  舊 `_ANALYZER_ENTITY_FIELDS` 原樣保留給 merge 族）。
- R1b 順手修（主上批准）：`CHAPTER_DIGEST_SYSTEM`（prompts.py:999）
  「守序中立陣營的守序中立陣營的」→ 單次。僅此一行，digest 其餘文字不動。
- R1c `_ANALYZER_BILINGUAL_POLICY` / `_ANALYZER_FILL_RULE` / `_TERM_TYPE_GUIDE`
  **原文不動**（merge 族 byte-identical 依賴）；分析模板改用新 RULES 塊。
  政策文字收緊（rule 3 冗餘合併）延後至 C2 隨 merge 模板重寫一併處理。
- R2 輸出 JSON 鍵契約逐字不變（書級 10 鍵；逐章 characters/terms/style_note+6 風格鍵）；
  rich 欄位一字不丟（prompts.py:509-512 主上指令）。
- R3 範圍外模板（VOTE_MERGE_*/MERGE_CHARACTER/CANONICALIZE/VOTE_STYLE）**不動
  schema/政策常數**（`_ANALYZER_ENTITY_FIELDS`/`_ANALYZER_BILINGUAL_POLICY`/
  `_ANALYZER_FILL_RULE` 原樣）；唯一變更 = identity 行（Q1=A）。交付 diff 清單
  證明「僅 identity 行變更、其餘 byte-identical」。
- R4 遵守 spec 硬約束（research §4 八條：雙語雙端、$target_rules SSOT、JSON 花括號、
  persona 單句、單趟替換、任意 src/tgt、輸出保護）。
- R5 新增 render 冒煙守卫測試。

## Acceptance Criteria

- [ ] AC1 `pytest tests/test_glossary.py tests/test_term_type_guide.py tests/test_analyzer_whitelist.py tests/test_analyzer_recovery.py tests/test_bilingual.py` 綠。
- [ ] AC2 render 冒煙：4 模板無裸 `$`、身份句==1、JSON 示例可解析、無重複 persona 片段、
  無簡體標記體標記詞（掃「术语」「输出」「体」等）。
- [ ] AC3 逐章 system ≤3500 字（基線 4901）；同一禁令全文在單一 prompt 內 ≤1 次。
- [ ] AC4 範圍外模板 diff 清單 = 僅 identity 行變更（其餘 byte-identical）。
- [ ] AC5 fake provider 實跑 1 章 → `normalize_chapter_evidence` 鍵集合不變。
- [ ] AC6 spec `prompts-conventions.md` 增補四段骨架約定。

## Out of Scope

- VOTE_MERGE_*/CANONICALIZE 的邏輯修改（歸 C2）；CHAPTER_DIGEST 除 :999 重複
  修復（R1b）外的任何文字。
- merge tier 行為變更、`normalize_chapter_evidence` 修改、欄位刪減。
- `_ANALYZER_BILINGUAL_POLICY`/`_ANALYZER_FILL_RULE`/`_ANALYZER_ENTITY_FIELDS`
  常數文字變更（R1c；收緊延後 C2）。

## Open Questions

（無——樣式契約與 Q1 已由主上定案。）

## 結局（2026-09-01 主上裁決，任務收口）

- **C1 設計 PARKED**：四段骨架/RULES 塊/短值 schema 實測未提升品質（無旗標下仍空），
  主上判定「低熵」→ 分析模板全量回退 V0.5（byte-identical 對齊 v11 晨跑實證形狀）。
  設計與備份存 `research/rollback-backup/`。
- **保留真修復**：①content_rating 白名單 11 鍵（AC 對應：原 R2 白名單契約修正）
  ②CHAPTER_DIGEST :999 persona 重複修復（R1b ✅）。
- **AC 修訂**：AC3（≤3500）隨短 schema 停機而作廢（V0.5=4901 為基準）；AC4/AC6
  被 V0.5 回退取代；AC1/AC2/AC5 以 V0.5 形狀重驗（1393 passed 全綠）。
- **根因歸檔**：雙根因（vLLM xgrammar 旗標 + 短值 schema）與排查紀律 →
  spec `prompts-conventions.md` §9。
