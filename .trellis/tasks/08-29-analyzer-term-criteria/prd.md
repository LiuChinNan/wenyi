# PRD：調校 analyzer 術語收錄準則

## 為什麼做（Why）

逐章分析（style scan）產出的 term.json 噪音過高、且漏抓真正影響譯文的條目。實證（`state/全人類が…_All.v5_bad/term.json` ch4，21 條中 8 條噪音）：

- **噪音**（譯者無對照表也譯得一樣）：満員電車、大教室、キャンパス、一号棟校舎、二号棟校舎、大学ノート、板書、ベンチ、講義
- **漏抓**（實際造成誤譯）：
  - `はうあーゆー` → 被譯「你好 悠！？」（音寫英語 "How are you" 被拆成「はうあー＋人名悠」，ch4.json index 185）
  - `ヤマトナデシコ` → 被譯「大和那德子！」（文化套語「大和撫子」被當人名音譯，ch4.json index 186）

根因在 `trans_novel/agents/prompts.py` 的 analyzer prompt：

- L579（ANALYZER_CHAPTER_SYSTEM）：`terms：本章出现的术语（专名/招式/物品/设定等）`——「物品」主動邀請噪音，無排除準則
- L531（_ANALYZER_FILL_RULE）：`人名、地名、专有名词尽量找全`——純 recall 極大化
- 對照 L819（GLOSSARY_EXTRACTOR_SYSTEM）已有「不要抽普通寒暄…常见词汇」排除句；analyzer 側缺等價物
- 兩處皆缺「必收」正向類別：音寫/轉寫外語、易誤判為人名的文化套語

## 第一性原理（收錄測試）

Glossary 是**翻譯裁決登記簿**，不是全書名詞百科。單一收錄測試：

> 沒有這條的譯者，會不會 (a) 前後譯得不一致，或 (b) 解析錯（誤當人名/誤拆音節）？

- 準則是「裁決需求」，**不是罕見度**（防誤殺：全裸 像常用詞但命中 (a)，必收）
- R-18 性語彙、本書虛構設定、人名/地名/組織：既有收錄不動

## 要改什麼（What）

僅改 `trans_novel/agents/prompts.py` 三個常數：

1. **L579 任務框**（ANALYZER_CHAPTER_SYSTEM 的 terms 項）：改為收錄/排除準則——
   - 排除：現實世界常見物品/場所/設施、日常寒暄、普通名詞（譯者不需裁決者）
   - 必收（新增三類）：
     a. 音寫/片假名轉寫外語、刻意變形發音（如 はうあーゆー=How are you 的音寫）：note 須還原實際語句與語感，target 給目標語擬態譯法
     b. 易誤判為人名的文化套語/慣用句（如 ヤマトナデシコ=大和撫子，非人名）：note 須寫明實義
     c. 反覆出現的咬字/變形發音模式（常駐角色的口音特徵）
   - 既有必收不動：人名/地名/組織、R-18 性語彙、本書虛構設定、招式/咒語等
2. **L515 term schema note 欄**（_ANALYZER_ENTITY_FIELDS）：加一句——source 為音寫/轉寫/刻意變形時，note 必須還原實際語句與語感
3. **L531**（_ANALYZER_FILL_RULE）：`尽量找全` 後加「寧缺毋濫：日常通用詞不收；收錄準則=譯者是否需要裁決（一致性或解析正確性）」

書級 ANALYZER_SYSTEM（L538-560）共用 _ANALYZER_ENTITY_FIELDS 與 _ANALYZER_FILL_RULE，隨 2、3 自動生效；若其 terms 任務框也有等價「物品」措辭則同步修正。

## 不做什麼（Not）

- 不動 GLOSSARY_EXTRACTOR_SYSTEM（L811，已有排除句）
- 不動 analyzer.normalize_chapter_evidence 三閘（source 字面命中/控制字符/schema 白名單）
- 不做 type 白名單驗證、不修幻覺讀音（`SETING`/`TERIM`/幻覺 reading 為獨立缺陷，另立任務）
- 不改 glossary store、不改翻譯/潤飾 prompt
- 不做無關重構（LLM 輸出保護原則照舊：不新增任何長度上限）

## 怎麼驗收（Verify）

1. `uv run pytest tests/ -k "analyzer or prompt"` 全綠（既有測試不回歸）
2. `uv run ruff check trans_novel/agents/prompts.py` 乾淨
3. Prompt 內容檢查（人工/腳本 grep）：
   - ANALYZER_CHAPTER_SYSTEM terms 項含排除準則與三個新增必收類別
   - 不含「物品」無限定措辭
4. 實測（需 LLM provider，成本一次逐章分析）：重跑 ch4 逐章分析 →
   - 噪音條（ベンチ/大学ノート/板書 等）不再出現
   - `ヤマトナデシコ`、`はうあーゆー` 在列，note 含實義還原
   - 此步可由主上擇期執行；若 provider 未配置則標記為待驗

## 約束

- 遵守 `.trellis/spec/backend/prompts-conventions.md`（prompt 片段組合、占位符規則）
- LLM 輸出保護原則：不因長度丟棄欄位
- 描述性欄位全 $tgt_label 書寫（雙語填寫政策不動）
