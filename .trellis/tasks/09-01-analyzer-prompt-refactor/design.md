# Design：分析提示詞重構（書級+逐章）

> 證據：parent `research/prompt-review-findings.md`。prd：本目錄 `prd.md`（樣式契約已定案）。

## 1. 骨架組裝（四段）

每個 system prompt = `_ANALYZER_IDENTITY`（新）+ ACTION（凍結原文）+ RULES 塊 + OUTPUT 塊 + 尾端塊。

```python
# prompts.py 新常數（佔位符經串接進 Template 本體解析，spec §5 模式）
_ANALYZER_TITLES = "守序中立陣營的性社會學教授、兩性心理學教授、資深R-18文學編輯、R-18小說翻譯項目前期分析師"
_ANALYZER_SKILLS = ("精通現代$src_label語用學、現代$tgt_label語用學、認知語言學、詞彙語義學、"
    "「$src_label vs $tgt_label對比語言學」、翻譯學、$tgt_label文學語感、Sexual Script Theory")
_ANALYZER_IDENTITY = "你是" + _ANALYZER_TITLES + "，具" + _ANALYZER_SKILLS + "，"
```

- 舊 `_ANALYZER_IDENTITY`（prompts.py:470-473）被新組合式替換；7 個 analyzer 族模板
  （ANALYZER/ANALYZER_CHAPTER/MERGE_CHARACTER/CANONICALIZE/VOTE_MERGE_CHARACTER/
  VOTE_MERGE_TERM/VOTE_STYLE）身份行統一變更（Q1=A 已批准）。
- **ACTION 凍結**：各模板任務句原樣保留（含咒語「用第一性原則、對抗性審查、思維鍊推理來」）。

## 2. RULES 塊設計（guide word + 例，無補丁語）

新常數（僅分析模板用；舊共享常數不動）：

- `_RULES_CHAR_SOURCE`（guide word：**字面出現**）：
  「characters 僅收本章原文【字面出現】者；source＝單一原文 token（含敬稱與讀音原形），
  禁括號/斜杠/空格拼接。例：✅『波多江』；❌『波多江（俺）』『波多江／俺』。」
  （取代原補丁式「不得从【已累积知识】搬入…」長句；「不得從【已累積知識】搬入本章
  未登場角色」的行為保留為一句：「不得列入本章未字面出現者」。）
- `_RULES_TERM_COLLECTION`（guide word：**裁決**；單鏈優先序）：
  「收錄測試＝譯者是否需要【裁決】（前後譯名不一致，或解析錯誤如誤當人名/誤拆音節）。
  優先序：裁決需求 → 白名單必收（人名/地名/組織、R-18 性語彙、本書虛構設定、招式/咒語）
  → 黑名單排除（現實常見物品/場所/設施、日常寒暄、普通名詞）。
  例：✅ はうあーゆー（音寫，誤拆即譯錯，note 須還原語句與語感、target 給 $tgt_label 擬態譯法）；
  ✅ ヤマトナデシコ（易誤判為人名，note 須寫實義）；❌ 教室（無需裁決）。」
  （取代三層疊加 :588-594；「必收三類」(a)(b)(c) 併入例句與白名單括註。）
- `_RULES_FILL`（guide word：**有據**）：
  「有據則填，無據不填（留空或『不明』）；寧缺毋濫。原名與原讀音須嚴格符合 $src_label
  來源；譯名力求自然且符合 $tgt_label 小說習慣；術語 target 須貼合全書語域與稱呼習慣
  （例：校園小說用『同學/學長』，非『小姐/女士』）。」
  （取代 :538-539 矛盾句；「每一欄都要填」刪除。）
- `_RULES_CHAR_FIELDS`（guide word：**欄位定義**；從 schema 字串值外移的規則）：
  sexual_excitation_cues（刺激通道列舉 visual∕auditory∕…＋何處發生/為何有效/效果/肉體反應）、
  sexual_inhibition_cues（性癖例舉 戀父…BD/SM）、sexual_desire_and_arousal 6 子鍵各一句、
  illustrate_reference 12 子鍵＋杯數對照表（平胸A/微乳B/標準C-D/豐滿E-F/巨乳G，僅女性）、
  note（自稱/口癖/敬語習慣＋鑑別度）。
- `_RULES_STYLE_KEYS`（逐章）：6 絕對風格鍵短值定義（原 :596 保留改寫）+ style_note 偏差定義。

## 3. OUTPUT 塊（schema 拆分，短提示）

```python
_CHARACTER_FIELDS_SCHEMA = (
    '  "characters": [{"source":"原文名（字面出現 token）", "reading":"读音(可空)", '
    '"target":"建议$tgt_label译名", "gender":"男/女/未知", "human":"種族/人類/日本人", '
    '"age":"設定年齡與感知外觀年齡", "sexual_excitation_cues":"…", "sexual_inhibition_cues":"…", '
    '"sexual_desire_and_arousal":{6子鍵}, "illustrate_reference":{12子鍵}, "note":"性格/语气特征"}]'
)
_TERM_FIELDS_SCHEMA = (
    '  "terms": [{"source":"原文词（字面出現 token）", "reading":"读音(可空)", '
    '"target":"建议$tgt_label译法", "type":"从【術語 type 分類指南】选最精确類別", '
    '"type_secondary":"受控子類型(可空)", "note":"術語語義解釋"}]'
)
```

- 欄位**鍵名與順序逐字不變**（host `_CHARACTER_FIELDS`/`_TERM_FIELDS`/白名單依賴）；
  值內僅短提示，長規則全部在 `_RULES_CHAR_FIELDS`。
- 舊 `_ANALYZER_ENTITY_FIELDS`（:513-524）**原樣保留**——merge 族模板續用，
  rendered byte-identical。C2 重寫 merge 模板時再換新版，屆時舊常數退役。
- `_TERM_TYPE_GUIDE` 原樣保留（已是 guide+例風格，被 schema 引用）。

## 4. 模板重寫映射

| 模板 | 變更 |
|------|------|
| `ANALYZER_SYSTEM` | identity 新 + ACTION 凍結 + RULES（術語收錄單術語收錄單鏈/欄位填寫/角色欄位規則）+ OUTPUT（content_rating/genre/tone/style_guide/6鍵 + 新 schema）+ `$target_rules` + 雙語政策（原樣） |
| `ANALYZER_USER` | 樣章 + 新 `_RULES_FILL`（不含舊 bilingual 全文——政策已在 system 尾端；user 端保留短提醒行「描述欄位一律 $tgt_label 散文」以守 spec §5 雙端要求） |
| `ANALYZER_CHAPTER_SYSTEM` | identity 新 + ACTION 凍結 + RULES（字面出現/術語單鏈/style_note+6鍵/角色欄位規則）+ OUTPUT（新 schema + style_note + 6鍵）+ `$target_rules` + 雙語政策（原樣） |
| `ANALYZER_CHAPTER_USER` | 基準/累積知識/原文 sections 原樣 + 新 `_RULES_FILL` + 短提醒行 |
| `CHAPTER_DIGEST_SYSTEM` | 僅 :999 重複修復（一行） |
| 其餘 5 個 analyzer 族模板 | 僅 identity 行隨新常數變更，其餘 byte-identical |

## 5. 簡繁統一

新寫入的 RULES/OUTPUT/骨架文字一律台灣繁體；`$term_guidance`（langprofile 產出）
不動。舊共享常數內的簡體（如 fill rule「请分析并输出」）不動（byte-identical 約束）。

## 6. 相容性與驗證

- **指紋**：分析模板文字變更 → 逐章分析全失效重算（預期；與 C2 合併後單次驗證 run）。
- **byte-identity 驗證法**：重構前先以腳本 render 全部 analyzer 族模板（src=ja）存基準檔；
  重構後 diff——範圍外模板須僅 identity 行差異。
- **守卫**：新增 `tests/test_analyzer_prompt_skeleton.py`：
  1) 4 分析模板無裸 `$` 殘留；2) 身份句計數==1（spec §3 驗證式）；
  3) JSON 示例可解析（沿用 test_glossary 括號掃描模式）；4) 無「陣營的守序中立陣營的」；
  5) 分析模板無簡體標記體標記詞（掃「术语」「输出」「小说」「书级」「汇总」）；
  6) 輸出鍵集合不變（對照 `_ANALYSIS_TOP_LEVEL_KEYS` 與逐章鍵）。
- **回退**：單 commit 粒度；`git checkout` 前先存 patch（架構師硬門檻）。

## 7. 取捨記錄

- 雙語政策 rule 3 冗餘**不在 C1 收緊**（byte-identical 約束優先）；C2 重寫 merge 模板時
  一併收緊並回測 08-28 失效模式。
- rich 欄位在逐章 schema **保留全套**（主上指令「一字不丟」+ C2 資料流依賴）；
  只把說明文字從 JSON 值內挪到 RULES 塊。
