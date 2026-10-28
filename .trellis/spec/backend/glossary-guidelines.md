# Glossary Guidelines

> 術語庫（glossary.db）契約與 R-18 源文錨定設計決策。
>
> **REDESIGN 更新（2026-08-13）**：本檔 §6 corrections 迴路已被主上 redesign
> 收斂（SSOT = T04 prd.md「REDESIGN 定稿」段）：corrections 結構 B（`pos` +
> `ner_dict_tags` 頂層 key 取代 `kind`）、NER 改走 HanLP `dict_tags`（移出
> overlay）、新增 `nlp_digest` 失效重譯。§6 與 REDESIGN 衝突的 v12 舊語已標
> `[DEPRECATED by REDESIGN（2026-08-13）]`；glossary SSOT 治理（§1-5）不受影響。
>
> **v12 補充（2026-08-12，主上定案 A）**：本檔 §6「corrections.json 與 nlp
> 標注修正迴路」——v12 方向（LLM 自動修正 POS/NER 標注 + translator 直接吃
> 標注）下，**corrections.json 是修正 SSOT，與 glossary.db 完全分離**：
> corrections 不觸 glossary store，glossary 仍只由 extractor/refine/resolve/
> seed 寫入。**sidecar = 只讀 raw baseline**（HanLP runner 唯一寫入者）；
> overlay = 消費端即時純函數不落盤。完整設計見
> `.trellis/tasks/08-10-T03-glossary-llm-loop/`（v12）+ `flow-diagrams.md`
> v12 段落；舊 v9 契約保留於 §6.7（DEPRECATED）。
> **心智模型不變**：NLP 標注是源文 lexical-evidence 投影；glossary 是已核准
> 譯法 SSOT；v12 只是讓標注本身可被 LLM 修正（corrections），修正後的標注
> 同時餵 translator（直接吃）與 extractor（間接通道保留）。

---

## Overview

術語庫是**已核准譯法的 SSOT（single source of truth）**，不是模型輸出的垃圾桶。本檔記錄三件事：

1. **`GlossaryStore.validate_term_input` 的完整可執行契約**（所有 writer 的 final gate）
2. **`GlossaryStore.validate_term_claim` 公開入庫入口**（收斂 extractor/refiner/manual 三條路徑，委派 `validate_term_input`；含 Evidence-Bound Lexical Claim 框架，見 §1.8）
3. **Oracle 駁回的範圍**（`SourceAnalysisRecord` 正式 record 等——未來 AI 不得重新引入）
4. **R-18 源文錨定意圖**（glossary 為何必須源文錨定、不能譯文軟化）

心智模型（handoff 0811_0133 §7）：

```text
源文可觀測事實             翻譯中觀測到的映射              已核准全書譯法
NLP token / POS / NER  ->  extractor LLM candidate  ->  glossary.db SSOT
```
- **Evidence-Bound Lexical Claim 框架（概念錨）**：NLP 標註是「源文 lexical-evidence 投影」（只回答源文出現了哪些詞，不回答怎麼譯）；extractor/refiner 輸出是「未授信 lexical claim」（待驗證的聲稱）；只有通過 `validate_term_claim` → `validate_term_input` 的 claim 才成為 `GlossaryTerm`（唯一被核准的映射）寫入 SSOT。見 §1.8。

- `GlossaryTerm`（store.py:40-65）：`source`(PK)/`target`/`reading`/`type`/`gender`/`aliases`/`first_chapter`/`note`/`status`。`source` 是 storage identity（raw PK）。
- 信心框架：種子/人工 resolve/Review 糾正 ＞ 抽取快照；recurrence≥2 高信心；軟化 target（肉棒→勃挺）低信心。
- **R-18 動機**：extractor 以「實際譯文」為 target 快照，被軟化就凍壞 → `prepare --nlp` 讓它看源文錨定（見 §5）。

---

## 1. `validate_term_input` 契約（7-section 模板）

> 本節是強制契約。任何改動必須維持下列行為；改動前先讀完 §1.4 的錯誤碼矩陣與 §1.6 的測試要求。

### 1.1 Scope / Trigger

- **範圍**：所有準備寫入 glossary.db 的 `GlossaryTerm` 的集中入庫前防禦。所有 writer（extractor / refiner）**必須**先過此函式再進 `upsert_term`。
- **觸發**：`extractor.extract_and_store`（extractor.py:304）與 `refiner.apply`（refiner.py:89）兩個呼叫點都先呼叫 `validate_term_claim(writer=..., ...)`（fix-4 收斂入口），再由它委派本函式作為 final gate。**禁止**繞過 `validate_term_claim` 直接 `upsert_term` 模型輸出，也禁止繞過本函式。
- **背景**：此函式是 oracle 審查 P1「glossary 入庫驗證未收斂」的落地（oracle_high_end_review.md §2 row 6、§5 step 3）。先前 extractor/refiner 各自驗證、metadata（aliases/note/reading/type/gender）無等效防禦，模型可把任意垃圾寫進 SSOT。

### 1.2 Signatures

```python
# glossary/store.py:281-288
def validate_term_input(
    self,
    term: GlossaryTerm,
    *,
    source_text: str | None = None,
    target_text: str | None = None,
    origin: str = "manual",
) -> GlossaryTerm:
```

- `origin` 取值：`"manual"`（預設）/ `"extractor"` / `"refiner"`。**只有 `"extractor"` 觸發 alias 源文命中規則**（§1.3-d）。
- `source_text`：僅在 `origin == "extractor"` 時被使用（alias 源文命中判斷）。
- `target_text`：**目前實作未使用**（保留參數）。target 的出現性驗證發生在更早的 extractor deterministic gate（extractor.py:151-154），不在本函式。未來 AI 不得假設本函式驗證 target 出現性。
- 回傳：`replace(term, aliases=cleaned)`（store.py:319）——`dataclasses.replace` 產生**新物件**，不 mutate 原 term。`from dataclasses import dataclass, field, replace` 在 store.py:19。
- 不合法時**拋 `ValueError`**，不回傳、不靜默修正 source/target。

### 1.3 Contracts（逐條可執行）

**（a）長度上限**（store.py:296-299）

- source 與 target 都必須滿足 `0 < len(x) <= _MAX_TERM_LEN`。
- `_MAX_TERM_LEN = 64`（store.py:32）。
- 違反 → `ValueError(f"invalid_term_source_length:{len(term.source)}")` 或 `ValueError(f"invalid_term_target_length:{len(term.target)}")`（錯誤碼含冒號與實際長度，供診斷）。

**（b）控制字元拒絕**（store.py:300-301）

- `_has_control_char(term.source) or _has_control_char(term.target)` → `ValueError("invalid_term_control_char")`。
- `_has_control_char`（store.py:35-37）= `any(unicodedata.category(ch) == "Cc" for ch in text)`——C0/C1 控制字元（含 `\x00`、`\x1f` 等）。目的：防模型輸出寫入不可見字元污染 SSOT。

**（c）alias 清洗與去重**（store.py:303-318）——**逐條規則，順序不可顛倒**：

1. `a = alias.strip()`——先 strip。
2. 空 alias（`not a`）→ 跳過。
3. **長度上限**：`len(a) > _MAX_TERM_LEN` → 跳過。⚠ **此條是 trellis-check 在初版 C1 漏掉後補上的，是 REQUIRED**——alias 不設長度上限等同給模型一個無界寫入通道（oracle P2 prompt budget 同源問題）。
4. 重複（`a in seen`）→ 跳過（去重）。
5. 控制字元（`_has_control_char(a)`）→ 跳過。
6. extractor 源文命中規則（見 d）→ 不命中跳過。
7. 通過全部 → `seen.add(a)`、`cleaned.append(a)`。

**（d）extractor alias 源文命中規則（THE SUBTLE PART）**（store.py:311-316）

```python
if (
    origin == "extractor"
    and source_text is not None
    and not (source_matches_text(a, source_text) or term.source in a)
):
    continue
```

- 條件成立時（origin=extractor 且提供 source_text），alias 只有滿足**任一**才保留：
  1. `source_matches_text(a, source_text)`——alias 是源文的子串（CJK 子串 / 拉丁 word-boundary，見 store.py:127-139）；**或**
  2. `term.source in a`——alias 是 source term 的**延伸**（source 加上後綴，如敬稱 さん/様/君）。
- 兩者皆不命中 → alias 被丟棄（清洗掉）。
- `origin != "extractor"`（manual / refiner）→ 此規則**不觸發**，alias 不做源文命中過濾。

### 1.4 Validation & Error Matrix

| 輸入條件 | 行為 | 錯誤碼 / 結果 |
|---|---|---|
| `len(source) == 0` 或 `> 64` | 拋 `ValueError` | `invalid_term_source_length:{n}` |
| `len(target) == 0` 或 `> 64` | 拋 `ValueError` | `invalid_term_target_length:{n}` |
| source/target 含 C0/C1 控制字元 | 拋 `ValueError` | `invalid_term_control_char` |
| alias 為空串（strip 後） | 跳過該 alias | 不出現在回傳 aliases |
| alias 長度 > 64 | 跳過該 alias | 不出現在回傳 aliases |
| alias 重複 | 跳過（保留首見） | 去重 |
| alias 含控制字元 | 跳過該 alias | 不出現在回傳 aliases |
| origin=extractor、alias 非源文子串且不含 source term | 跳過該 alias | 不出現在回傳 aliases |
| origin=extractor、alias 命中源文**或**含 source term | 保留 | 出現在回傳 aliases |
| origin=refiner/manual、alias 任意（通過 a–c 檢查） | 保留 | 出現在回傳 aliases |
| 全部合法 | 回傳 `replace(term, aliases=cleaned)` | 新 `GlossaryTerm`，原物件不變 |

### 1.5 Good / Base / Bad Cases

**Good case（敬稱 alias 保留——`term.source in a` 條款存在的理由）**：

```python
# source term 堀北 + 敬稱 さん → alias「堀北さん」
# 源文句子「堀北在屋上。」不含「堀北さん」這個 verbatim 子串
term = GlossaryTerm(source="堀北", target="堀北", aliases=["堀北さん"])
result = store.validate_term_input(term, source_text="堀北在屋上。", origin="extractor")
assert result.aliases == ["堀北さん"]   # ✅ 保留
```

**Base case（一般 alias 命中源文）**：

```python
term = GlossaryTerm(source="堀北", target="堀北", aliases=["堀北", "堀北さん"])
result = store.validate_term_input(
    term, source_text="堀北在教室。", origin="extractor"
)
assert result.aliases == ["堀北", "堀北さん"]  # 堀北=源文子串；堀北さん=含 source term
```

**Bad case（捏造 alias 被丟棄）**：

```python
# 「banana」既不是源文子串，也不含 source term「堀北」→ 模型捏造，丟棄
term = GlossaryTerm(source="堀北", target="堀北", aliases=["banana"])
result = store.validate_term_input(term, source_text="堀北在屋上。", origin="extractor")
assert result.aliases == []   # ✅ 捏造 alias 不凍進 SSOT
```

**Bad case（長度 / 控制字元拋錯）**：

```python
with pytest.raises(ValueError, match="invalid_term_source_length"):
    store.validate_term_input(GlossaryTerm(source="x" * 65, target="译名"))
with pytest.raises(ValueError, match="invalid_term_control_char"):
    store.validate_term_input(GlossaryTerm(source="原\x00文", target="译名"))
```

### 1.6 Tests Required

既有測試（不得刪弱）：

- `tests/test_glossary.py::test_validate_term_input_rejects_invalid_fields_and_cleans_aliases`（test_glossary.py:163-179）——長度拋錯、控制字元拋錯、alias 去重+清洗+extractor 源文命中（`["堀北", "堀北さん"]` 保留）。
- `tests/test_glossary_agents.py::TestExtractor::test_extract_and_store`（test_glossary_agents.py:125-160）——**端到端綠燈測試**：`堀北さん` alias 經 extractor 全鏈路（extract → validate → upsert）後保留為 `["堀北さん"]`。此測試曾因「字面 source-only 匹配」而紅（見 §1.7），是 `term.source in a` 條款的回歸守門員。

補強要求（若未來重寫測試，必須覆蓋）：

- assert `堀北さん` 在 `origin="extractor"` 下保留（Good case）。
- assert 捏造 alias（如 `banana`）在 `origin="extractor"` 下被丟棄（Bad case）。
- assert 超長 source/target/alias 與控制字元拋 `ValueError`（錯誤碼精確匹配）。
- assert `origin="refiner"` 時 alias 不做源文命中過濾（refiner 無 source_text 語境）。

### 1.7 Wrong vs Correct

**Wrong（字面執行 oracle 規則——已踩過的坑，勿重蹈）**：

> oracle/handoff 字面規則：「alias 必須命中 source_text」。實作只做 `source_matches_text(a, source_text)`，**沒有** `term.source in a` 條款。

後果（真實發生）：合法敬稱 alias `堀北さん`（source term 堀北 + さん）不是源文句子「堀北在屋上。」的 verbatim 子串 → 被丟棄 → `tests/test_glossary_agents.py::TestExtractor::test_extract_and_store` 由綠轉紅（期望 `['堀北さん']`，實得 `[]`）。

**Correct（現行行為）**：

> `source_matches_text(a, source_text) OR term.source in a`。敬稱/後綴延伸（さん/様/君）保留，捏造 alias（banana）仍丟棄。

**未來 AI 不得**「簡化」回字面 source-only 匹配——那會再次殺掉敬稱 alias。此條款是**有意設計**，不是疏忽。

---

## 1.8 `validate_term_claim` 公開入庫入口（oracle 收斂建議的落地）

> 來源：oracle 高階審查（research/oracle_high_end_review.md §2 row 6、§5 step 3，P1「glossary 入庫驗證未收斂」）。**所有 writer（extractor / refiner / manual）現在都必須透過 `validate_term_claim` 進庫，再由它委派 `validate_term_input` 作為 final gate。** 這是把先前散落在 extractor/refiner 各自驗證邏輯收斂成單一可審計入口（fix-4 落地，store.py:321-378）。

### Evidence-Bound Lexical Claim 框架（本任務的概念錨）

- **NLP 標註 = 源文 lexical-evidence 投影**：HanLP 輸出是「源文可觀測的詞彙/實體證據」，只回答「源文出現了哪些詞」，不回答「該怎麼譯」。它**不是** glossary 候選。
- **extractor / refiner 輸出 = 未授信 lexical claim**：LLM 對一個 source 主張「它的 target / reading / aliases 是 X」——這是待驗證的聲稱，不是事實。
- **`GlossaryTerm` = 唯一被核准的映射**：只有通過 `validate_term_claim` → `validate_term_input` 的 claim 才被允許寫入 glossary.db SSOT。
- 這個框架解釋了為什麼 glossary 必須 source-anchored（§5），以及為什麼 `validate_term_claim` 是「聲稱進庫前的最後一道關卡」而不是「又一個 validator」。

### 1.8.1 Signatures

```python
# glossary/store.py:321-329（fix-4 新增）
def validate_term_claim(
    self,
    term: GlossaryTerm,
    *,
    writer: str,                       # 取值 "extractor" | "refiner" | "manual"
    expected_source: str | None = None,
    source_evidence: str | None = None,
    target_evidence: str | None = None,
) -> GlossaryTerm:
```

- `writer`：`str`，非法值（不在三取一）→ `ValueError(f"invalid_writer:{writer}")`。
- `expected_source`：extractor/refiner **必須**提供（identity binding，防止模型輸出換掉 source PK）；manual 可省。
- `source_evidence`：extractor **必須**提供（源文句子，用於 source 出現性 gate 與 alias 源文命中規則 §1.3-d）；refiner/manual 不驗證出現性。
- `target_evidence`：**當前接受但未使用**——target 出現性由更早的 `extract()` deterministic gate（extractor.py:149-154）負責；歷史對齊後的 target 可能不在當前批次譯文中，故不在本函式複核。未來若啟用需先讀 §1.3 與 oracle §2 row 7。
- 回傳：通過後的 `GlossaryTerm`（經 `validate_term_input` 清洗 aliases）。
- **委派關係（關鍵）**：內部呼叫 `validate_term_input(term, source_text=source_evidence if writer=="extractor" else None, target_text=None, origin=writer)` 作為 **final gate**。`validate_term_input` 契約（§1）完全不變——`validate_term_claim` 是收斂入口，不是新 validator、不是 thin wrapper、不是新 record class（oracle 駁回的新 class 見 §3）。

### 1.8.2 各 writer 的驗證語意與錯誤碼

| writer | 必須參數 | 額外 gate | 違反錯誤碼 |
|---|---|---|---|
| `extractor` | `expected_source`, `source_evidence` | identity binding + source 出現性（`source_matches_text`）+ alias 源文命中（§1.3-d） | `missing_expected_source` / `source_mismatch` / `missing_evidence_text` / `source_not_in_evidence` |
| `refiner` | `expected_source` | identity binding（`term.source == expected_source`） | `missing_expected_source` / `source_mismatch` |
| `manual` | 無 | 僅過 `validate_term_input` 基礎防禦 | （沿用 §1.4 矩陣） |

> 所有錯誤碼都與 `validate_term_input` 一致地拋 `ValueError`；`validate_term_claim` 自身新增的碼：`invalid_writer:{w}`、`missing_expected_source`、`source_mismatch`、`missing_evidence_text`、`source_not_in_evidence`。

### 1.8.3 Wrong vs Correct（收斂前 vs 收斂後）

**Wrong（收斂前——oracle 指出的散裂）**：
- extractor 在 `extract_and_store` 內聯做一部分驗證，refiner 在 `apply` 內聯做 `expected_source` 檢查，manual 直接 `upsert_term`。三條路徑、三套不完全一致的防禦。模型可在 refiner 路徑繞過 extractor 的 alias 規則。

**Correct（收斂後）**：
- 三條路徑都呼叫 `validate_term_claim(writer=...)` → 統一委派 `validate_term_input`。防禦邏輯單點維護；未來 AI 改驗證只需改 store.py 一處，不會有路徑漂移。

### 1.8.4 術語 type 白名單 SSOT + 抽取端結構閘門 + reviewer 預設 noise（2026-08-25，task `08-25-glossary-extract-gates`）

> 背景：glossary-review 實測一本書炸出 1806 條、89% keep，其中大量普通名詞、整句對話、幻覺 type（實測 90+ 種 type 字串，「動作」根本不在代碼或 prompt 清單中）。根因是 extract 端無閘門 + reviewer 偏 keep。本節收口「閘門前移」契約。

#### 1.8.4.1 type 白名單 SSOT（單一來源，禁止使用第二份清單）

- **SSOT 常數**：`trans_novel/glossary/store.py` 的 `TERM_TYPE_PRIMARY_ORDER`（有序 tuple，新詞表：OntoNotes 5.0 NER 類型 + 受控 enum `TERM/CONCEPT/SETTING/BODY_PART/ACTION/STATE/TITLE/ITEM`；**取代舊中文 `TERM_TYPE_ORDER`**）+ `TERM_TYPE_PRIMARY_SET: frozenset`（供校驗）。舊中文類型（人物/地名/组织/术语/招式/称谓/敬称/口癖/固定表达）為 legacy 值：讀取容忍不炸（`from_row`），新寫入一律歸一新詞表（白名單外 → `TYPE_TERM`）。
- **prompt 必須引用同一來源**：`GLOSSARY_EXTRACTOR_SYSTEM` 的 `$term_types` 占位由 `prompts.render()` 注入 **`_TERM_TYPE_GUIDE`**（2026-08-29 起，task `08-28-term-type-guide`——26 類型 × 一行描述 + 虛構產物→SETTING 裁決 + TERM 禁 catch-all；取代舊 `"/".join(TERM_TYPE_PRIMARY_ORDER)` enum 清單）。**禁止在 prompt 模板裡再寫第二份類型清單**——防漂移測試（`tests/test_term_type_guide.py`）斷言 guide 類型名 ⊆ `TERM_TYPE_PRIMARY_ORDER` 且三處模板（analyzer fields / vote-merge / extractor）皆含注入。
- **type 歸一化 SSOT**：`_normalize_term_type(raw)` 為唯一規則，被 `validate_term_claim` 與 `upsert_term` 共用（analyzer 直寫路徑亦覆蓋，見 P1-4a）。白名單外 type（幻覺 enum/舊中文 enum/legacy 残留/空值）→ 歸一 `TYPE_TERM`，不 reject；`称谓/敬称/口癖/固定表达` 因匹配邏輯依賴保留原值（`_SOURCE_ONLY_TYPES`）。
- **target 校驗 SSOT**：`validate_target_for_pair(target, rules)` 為純 predicate（None=valid，非 None=機器可讀 rejection reason），規則來自資料 `LANGUAGE_PAIR_RULES`（per-pair；現僅填 `ja->zh-TW`：禁假名 `[ぁ-んァ-ヶ]`、禁 `々`、禁括註含日文；「ー」豁免）。**只驗證不改寫**——違規條目 `upsert_term` 回 `"rejected"`，不拆段、不猜測替代譯法（v2 定案，取代已刪除的 `_sanitize_term_target` salvage）。空 target（manual source_only 條目）跳過 target 規則。
- **subtype**：`type_secondary` 新欄位存 subtype（如 `speech_habit/slang/colloquial`），不影響 primary 白名單判定。
- **擴充白名單的代價**：只能改 `TERM_TYPE_PRIMARY_ORDER` 一處（store.py），並同步更新 `TERM_TYPE_PRIMARY_SET`；改完跑 `pytest tests/ -k glossary`。
- **27 類型白名單（09-04-foreign-lang-extract-type）**：新增 `FOREIGN_LANG`（外國語）為一級類型；`_TERM_TYPE_GUIDE` 補齊全部 27 類（DATE/TIME/CARDINAL/ORDINAL/PERCENT/MONEY/QUANTITY/ITEM/FOREIGN_LANG），總則改「禁止以 TERM 當 catch-all」；`GLOSSARY_EXTRACTOR_SYSTEM` 新增「外國語」單獨抽取段（原文直出 + 片假名轉寫，標原文語言+原字，target 依書級風格簡報（content_rating/genre/tone/style_guide）定譯，收錄門檻=裁決需求）。防漂移測試 `test_term_type_guide.py` 8/8 綠。
- **28 類型白名單 + FOREIGN_LANG 原字硬閘（09-05-glossary-idiom-split）**：新增 `IDIOM`（俗語/諺語/成語/歌詞核心短語/劇文短語/文化承載/雙關/轉用隱喻，不建議直翻；`type_secondary` 載 idiom_kind `proverb/saying/lyric/drama_quote/wordplay/cultural_ref/metaphor`；出現 1 次亦收，但仍受 `_MAX_TERM_LEN=64` + 整句拒收約束，整句不入庫、只收核心短語）。類型優先序：`IDIOM` > `FOREIGN_LANG`（文化/雙關義主導者歸 IDIOM，原語仍寫 note）；僅「譯法依賴知曉原文」的外語歸 `FOREIGN_LANG`（日常借詞如サラリーマン/ゼミ維持 NORP/CONCEPT）。硬閘：`validate_term_claim` 在 type 歸一**後**檢查——`type==FOREIGN_LANG` 且 note 無 `原語:`（ASCII `:` 0x3A，格式 `原語: <語言> <原字拼寫>`）→ `ValueError("missing_orig_spelling")`；位置僅收斂邊界（`upsert_term`/seed 直寫不受閘）。`GLOSSARY_EXTRACTOR_SYSTEM` §4 note 指令須與閘格式一致，否則 FOREIGN_LANG 抽取被 `except ValueError: continue` 全靜默丟棄（tre-2 實修）。禁止寫死類型計數（「26 類型」已兩處漂移，改指向 `store.TERM_TYPE_PRIMARY_ORDER` SSOT）。驗收：`tests/test_glossary.py`（IDIOM 保留/缺原語拒收/有原語放行）+ `test_term_type_guide.py` 防漂移綠。
- **可執行契約（外國語）**：
  - **type 流通**：LLM 回傳 `type=FOREIGN_LANG` → `extractor.extract` 讀取（extractor.py:191 讀 `type_primary`/`type`）→ `validate_term_claim` → `_normalize_term_type`：`FOREIGN_LANG` 已入白名單 → **保留**（白名單外才歸一 `TYPE_TERM`，store.py:24）。
  - **source 錨定**：外國語 source 仍走既有 deterministic gate（`source_matches_text(source, source_text)`，extractor.py:177）——source 必須是源文【字面出現】的單一 token（原文直出外語或片假名轉寫外語），不命中即 `continue` 整條丟棄。
  - **target 語義契約**：外國語 target = 當地語言（如日文）轉化後的語義，**不得直譯原文外語**（例：フリーター target=自由職業者，非 "freeter" 直譯）；`note` 標明原文語言+具體原字（例：「英文 freeter 的片假名轉寫」）。
  - **書級 scope（style brief）**：外國語 target 推導掛**既有** `style` 參數（`Analyzer.style_brief`，analyzer.py:1068）——簡報已帶 `content_rating`/`genre`/`tone`/`style_guide`（+ 6 風格鍵 + 角色），經 `glossary_extractor_user` 的 `【書級風格簡報】`（`$style`）注入；**不新增** `$aging`/`$gene` 等獨立變數（YAGNI，複用既有 style 簡報漏斗，見 §2.1 風格單漏斗）。
  - **收錄門檻（防炸量）**：只收「譯者需要裁決」（前後譯名一致性）的外國語；常見片假名外語（マンション/コンビニ）不收。
  - **驗收**：`uv run ruff check`（綠）+ `uv run pytest tests/test_term_type_guide.py`（8/8 綠）+ `uv run pytest tests/ -k glossary`（166 過，1 既有紅燈 `test_full_closed_loop` 基線也紅，非本任務）。

#### 1.8.4.2 抽取端結構性拒收（extractor 層，整條拒收，不截斷）

- **入口**：`trans_novel/glossary/extractor.py` `_is_structural_reject(source)`，**位於 deterministic 驗證（source/target 字面命中）之前**；命中 → `continue` 整條丟棄。
- **規則**：source 經 `.rstrip()` 後為空，或**以句末標點終止**（`_SENTENCE_FINAL = 。！？…!?｡`），或 `len > _MAX_TERM_LEN`（複用 store 的 `_MAX_TERM_LEN=64` 常數）→ 拒收。
- **LLM-OUTPUT-PRESERVATION 合規**：本閘門走 glossary store SSOT 鍵例外先例（`store._MAX_TERM_LEN`），**只整條拒收，絕不切片/截斷 LLM 回傳**；與 `llm-output-preservation.md` 一致。
- **已知局限**：無句末標點的對話句（如 `うわーっ、これって結構疲れるんだねえ`）不會被此閘門擋掉；此類由 §1.8.4.3 reviewer 預設 noise 在 review 端補刀（不入 SSOT）。若要從 extract 端再擋，需新增「含 `、`/`，` 且長度超閾值」啟發式（scope 擴大，未納入本 task）。

#### 1.8.4.3 reviewer 預設 noise（R3，方向反轉）

- **prompt**：`GLOSSARY_REVIEWER_SYSTEM` 改為「拿不准就 noise（漏收成本低于污染 SSOT），宁缺毋滥」（`prompts.py:965`）。
- **cli 預設**：`_run_glossary_review` 中模型未回覆/非法 verdict 的條目 → 預設 `verdict="noise"`（`cli.py:2796-2801`），理由字串標註「模型未回复，默认 noise」。人工白名單（`glossary.keep=1`）仍無條件 keep。
- **取捨**：漏收（下次抽取可再捕）成本 << SSOT 被普通名詞污染（需手動清庫）。故偏 noise。

#### 1.8.4.4 R4 glossary 抽取端停用 NLP 注入（2026-08-25 v2，用戶裁示）

- **決策**：glossary 抽取 prompt（`GLOSSARY_EXTRACTOR_USER`）不再注入 NLP 標註——`$nlp_annotations` 佔位已從模板移除；`extractor.extract` / `extract_and_store` 的 render 呼叫改傳 `nlp_annotations=""`。理由：NLP 高頻名詞是 over-extraction 的誘餌；用戶改以手動 review tokenizer 處理日文術語抽取，不需自動 NLP 提示。
- `render_nlp_annotations` 函數**保留**（仍被 translator / orchestrator 用於翻譯輔助，非抽取源頭）；其輸出還原為原始「高频名词（源文）」標頭（v1 的「請勿抽取」改標已撤銷，因 glossary 不再消費）。
- **不動 translator 的 NLP 注入**（`prompts.py:129` TRANSLATOR_SYSTEM 仍注入，翻譯需實體標註輔助）。若日後要全拔，需另行評估翻譯品質影響。

#### 1.8.4.5 驗收測試（必須存在且綠）

- `tests/test_glossary.py::test_validate_term_claim_normalizes_out_of_whitelist_type`：白名單外 type 歸一「术语」、白名單內保留、與 `TERM_TYPE_ORDER` 一致。
- `tests/test_glossary_agents.py::test_extract_rejects_whole_sentence_source`：整句 source 入庫前被丟棄。
- `tests/test_glossary_agents.py::test_structural_reject_rule_boundaries`：判定邊界（。！？…!? + >64 字拒收；短詞/無標點對話句不拒收，顯式記錄局限）。
- `tests/test_glossary_agents.py::test_malformed_output_handling_and_no_db_change`：未回覆/非法 verdict 全計入 `noise`（現斷言 `noise==4`）。

#### 1.8.4.6 括號污染源清洗 A 提取前哨 / C 審校側拆分（2026-08-26，task `08-26-glossary-parenthetical-cleanup`）

- **問題**：術語 `source` 偶見 `xxx(yyy)` 形（xxx=原文標籤，yyy=譯文標籤被塞進 source）。`source_matches_text("xxx(yyy)", "xxx")` 失敗 → 對齊時永不命中，等同死條目。
- **硬約束（mapping source first）**：拆分前必須 `source_matches_text(inner, source_text)` 為真，否則不拆（避免誤拆合法括號術語）。
- **A 提取前哨**：`GlossaryExtractor.extract` 在 `source=_text(...)` 後、`_is_structural_reject`/`source_matches_text` 閘前，套用 `split_parenthetical_source(source, source_text)`；命中則 `source=inner`，模型 `target` 為空時補 `target=outer`。
- **C 審校側拆分**：`glossary-review --apply` 對 verdict=keep 且 source 命中 `xxx(yyy)` 的既有條目，內層命中源文時重鍵為 `source=xxx` + `target=yyy`（保留原 target/型別/別名/白名單標記）；`inner` 已存在則直接丟棄污染條目。dry-run 不改庫。
- **共享函式**：`split_parenthetical_source(source, source_text) -> tuple[str,str] | None`（`store.py`，正則 `^\s*(.+?)\s*[（(]\s*(.+?)\s*[)）]\s*$`）。
- **驗收**：`tests/test_glossary_agents.py::TestParentheticalCleanup`（`test_split_parenthetical_source` / `test_extractor_splits_parenthetical_source` / `test_extractor_keeps_parenthetical_when_inner_not_in_source` / `test_review_split_parenthetical_apply` / `test_review_split_parenthetical_dry_run_no_db_change`）。

#### 1.8.4.7 語言對規則引擎 + 人機分工（2026-08-27，task `08-26-term-write-boundary-sanitize` v2）

> 背景：v1 salvage（`_sanitize_term_target` 拆段搶救純中文段）已退役——「把猜測寫進 SSOT = 污染」。
> v2 定案（主上裁決 Q1=A 通用 schema 只填 ja→zh-TW / Q2=A 空 target=source_only / Q3=C+A glossary-set+refine / Q4=A 移除 LLM reviewer）：
> 規則引擎**只驗證不改寫**；內容品質由人工 + `glossary-refine`。
> 哲學：不期待一次 LLM run 99% 正確；系統只保證 **100% 規則上錯誤被攔截**。

##### 1. Scope / Trigger
- 觸發：任何改動 glossary target 寫入/校驗、`glossary-*` CLI、review 流程、target 生產者 prompt 的工作。

##### 2. Signatures
- `LanguagePairRules`（frozen dataclass，`store.py`）：`pair` / `forbidden_scripts` / `forbidden_chars` / `annotation_regexes`
- `LANGUAGE_PAIR_RULES: dict[str, LanguagePairRules]`——**規則=資料**；現僅填 `ja->zh-TW`（`ja->zh` 別名相容 config `target_lang="zh"`）；ENG→zh_TW / zh_CN→zh_TW / zh_TW→JAP 日後加 dict entry 即擴
- `validate_target_for_pair(target: str, rules: LanguagePairRules) -> str | None`——純 predicate：None=valid；非 None=`"<rule>:<detail>"` 機器可讀原因。**不回傳替代 target、不拆段**
- `get_pair_rules(pair) -> LanguagePairRules | None`（2026-08-28）——**唯一合法查詢入口**：雙方鍵正規化 `.strip().lower().replace("_","-")` 後比對；無規則資料的對（含 `None`）回 None 不拋錯
- `review_term_verdict(term, pair="ja->zh-TW", source_evidence=None) -> tuple[str, str]`——規則化 verdict（取代 LLM reviewer）：`("keep"|"noise", reason)`
- `GlossaryStore(db_path, pair="ja->zh-TW")`
- CLI：`glossary-set <epub> <source> <target>`（手動填/改 target，過規則驗證，違規 Exit 2 不寫）；`glossary-refine <epub> <source> [--dry-run|--apply]`（重用 glossary prompt + `_term_chapter_context` 章節上下文重譯單條目；apply 前過完整 `validate_term_input`）

##### 3. Contracts
- **寫入路徑全表**（非空 target 一律過 pair 規則）：`validate_term_input`（raise）/ `upsert_term`（回 `"rejected"`）/ `analyzer.normalize_chapter_evidence`（skip 該條）/ `set_term_field`+`resolve_term`（人工顯式覆寫，仍過 `_validate_target_write`：長度+控制字元+pair 規則）
- **空 target**：僅 `origin="manual"` 允許 → `status="source_only"`；`glossary-set`/`glossary-refine` 填入後轉 `ok`；非 manual 空 target 拒收
- **source 控制字元檢查與 target 空否脫鉤**——永遠執行
- **`$target_rules` prompt 變數**：`render()` 從 `LANGUAGE_PAIR_RULES` 生成注入（見 `prompts-conventions.md` §6）；4 生產者（extractor / analyzer fields / vote-merge / history・refiner）模板**不得硬編碼語言規則**
- **鍵正規化查詢（2026-08-28 事故驅動，task `08-28-fix-pair-key-bilingual-policy`）**：任何規則查詢一律走 `get_pair_rules(pair)`，**禁止** `LANGUAGE_PAIR_RULES.get(原始 tgt code)`——config `target_lang="zh_TW"`（底線）組出 `"ja->zh_TW"` 不在 dict（鍵為 `"ja->zh-TW"`）→ `rules=None` → target 閘**靜默失效** + `$target_rules` 渲染 fallback，kana 禁令從未進 prompt（v6 實證：31/235 條日文 target 過閘、書級 scope 全日文）。7 呼叫點已切換；**禁止新增寫死鍵**（如 `"ja->zh_TW"`）；`GlossaryStore` 預設 `pair="ja->zh-TW"` 為歷史巧合，勿模仿
- **分層**：store（核心）**不得 import 消費者模組**（extractor）——structural predicate（`_is_structural_reject`/`_SENTENCE_FINAL`）以 store 為 SSOT，extractor 反向消費（F4 教訓）

##### 4. Validation & Error Matrix

| 條件 | 結果 |
|---|---|
| target 含假名 `[ぁ-んァ-ヶ]` | `forbidden_script:[ぁ-んァ-ヶ]` → reject |
| target 含 `々` | `forbidden_char:々` → reject |
| 括註內含假名/々 | annotation_regex → reject |
| 單獨「ー」 | 豁免 → valid |
| 空 target + manual | valid → `source_only` |
| set/refine 違規 target | CLI Exit 2 報錯不寫 |
| review 任一規則違反 | verdict=noise（帶原因）→ retire；全過 → keep（人工 keep=1 白名單仍無條件保留） |

##### 5. Good/Base/Bad Cases
- Good：`冰箱`、`部室（社團室）`、`小夏帆`、`ー`
- Bad（state 實證 7 條）：`媒體（マスコミ）`、`サラリーマン（上班族）`、`ハーレム／後宮`、`食衣病毒（通稱「服食ウイルス」）`、`莉々子`、`与野莉々子`、`研討課／ゼミ`

##### 6. Tests Required
- `tests/test_glossary.py`：negative fixtures 7 條全 reject；正例+空 target valid；`set_term_field`/`resolve_term` 拒 dirty target；`review_term_verdict` 規則判定；`test_producer_prompts_have_target_rules`
- `tests/test_cli.py::TestGlossaryCliBoundary`：glossary-set 寫入+驗證失敗；refine dry-run/apply；apply 違規 Exit 2；review verdict
- `tests/test_glossary_agents.py`：analyzer 規則拒收（`normalize_chapter_evidence`）

##### 7. Wrong vs Correct

#### Wrong
```python
# v1 salvage：拆段搶救——把「猜測」寫進 SSOT
seg = first_non_kana(re.split(r"[／（）()]", target))  # 媒體（マスコミ）→媒體（猜的）
term = replace(term, target=seg)                       # 猜測污染入庫
```
#### Correct
```python
# v2：只驗證不改寫
reason = validate_target_for_pair(target, rules)
if reason:
    return "rejected"  # 或 raise / skip；原值不動，人工可用 glossary-refine 補救
```

#### 1.8.4.8 語氣/代名詞 stoplist：speech markers 不進 glossary SSOT（2026-09-05）

> 事故：`あたし/アタシ/俺/お前/きみ/わたし` 以及實測追加的 `あんた/テメェ/ヤツ`
> 被自動抽取成 glossary 主條，target 多為「我/你」。這會把角色語氣污染為全書術語。
> 語氣歸 `analysis.characters[].pragmatics`；glossary 只存需裁決的 lexical mapping。

> Why（09-05-speech-marker-ssot，主上確認）：glossary 是全局 `source→target`
> 靜態指稱契約，自称/敬语是隨說話人×聽者×場景變化的語用指示——同一 `君/俺/さん`
> 在不同關係下中文譯法不同（你/他/小X/零主語），靜態映射在語言學上是錯誤抽象。
> 訊號由 pragmatics 七欄（`target_voice` 须寫目標語可執行指令，不得抄 `俺/アタシ` 等
> 源標記，`prompts.py:559`）+ canonical alias（`波多江秀一` 收 `俺`，`prompts.py:702`）
> 承載，經 `render_pragmatics_lock`（`translator.py:98`）注入翻譯。此條是 NER
> 手册之外的獨立 MT 理由：勿以「NER 不標」為據，亦勿因「分析需第一人稱判性別」
> 而把輸入信號写成输出映射（`langprofile.py:65` 輸入側不動）。

- **入口**：`is_speech_marker(source)` 是 glossary 准入 predicate；`review_term_verdict`、`validate_term_claim` 的 auto writer gate、`GlossaryExtractor.extract`、`Analyzer.seed_glossary` 共用。
- **第二 predicate（09-05-speech-marker-ssot）**：`is_speech_mark(canon)` 為 R6 派生判定——裸詞精確命中**或**歸一後 `endswith` 任一敬語後綴（如 `田中さん`），供 `understanding._sync_glossary_aliases` 的 `drop_speech_marks` 門。兩 predicate 共用同一 SSOT 底層元組（`_SPEECH_PRONOUNS_RAW` + `_HONORIFIC_SUFFIXES_RAW`，經 `_match_text` 歸一），消除 store/understanding 雙源漂移（代名詞取並集，Q1-A）。
- **作用域**：只攔自動 writer（extractor/refiner/analyzer seed）。manual 路徑不攔，主上可顯式保留例外。
- **資料形狀**：stoplist 包含常見日語第一/第二/第三人稱與語氣 marker 變體；新增變體需先有 state 實例或測試 fixture，不靠空想擴表。
- **清庫**：存量污染用 `GlossaryStore.retire_term()` 或 glossary-audit 生成的冪等 repair 腳本軟刪，禁止手寫裸 SQL UPDATE。

| 條件 | 行為 |
|---|---|
| auto writer 產出 speech marker source | 拒收/跳過；不進 `ok` SSOT |
| glossary-review 遇 speech marker | verdict=`noise`, reason=`speech_marker` |
| 存量 auto speech marker | `status='retired'`，保留 provenance/note 歷史 |
| manual writer 明確寫入 | 不被 stoplist 阻擋；仍過 target pair 規則 |

**Tests Required**：`test_is_speech_marker_predicate`、extractor 拒收 speech marker、analyzer seed 不寫 speech marker、review verdict=`noise/speech_marker`。

#### Wrong
```python
GlossaryTerm(source="俺", target="我", provenance="auto")  # 角色聲音污染 glossary SSOT
```
#### Correct
```python
is_speech_marker("俺")  # True；auto writer skip/retire，角色語氣寫入 pragmatics
```

---

## 1.9 `set_term_field` 契約（Q6，2026-08-15 主上裁示 + 2026-08-16 快捷 flag 定案）

> **主上原話 verbatim（2026-08-16，一字不改）**：
>
> 「Hey Hey, glossary --set term give it an gender aliases, like `--female` as
> `--gender 女` and other genders ?」
>
> （glossary set 的 gender 快捷 flag 需求直接出處——主上不要每次打
> `--field gender --value 女`，要 `--female` 這類語義化 flag；master-quotes §13）
>
> **Q6 原裁示（2026-08-15）**：`glossary set TERM --field value`（如
> `--gender 女`）；gender 值域 `男/女/未知`（存既有 `GlossaryTerm.gender`，
> store.py:46/74，不新增欄位）。

### 1.9.1 Scope / Trigger

- **範圍**：`glossary set` CLI 命令的人工顯式覆寫路徑（store.py `set_term_field`）。
- **語意**：與 `upsert_term` 的 **COALESCE 合併**（store.py:416 不覆寫既有值）
  不同——set 是**顯式覆寫**：直接 UPDATE 欄位（不合併、不記 conflict、
  不 COALESCE）。主上裁示「glossary set TERM --gender 女 直接改字段」——
  人工覆寫是 100 分續修入口，不得被 upsert 的「補全不覆寫」語意吞掉
  （價值排序：主上續修 100 > LLM 草稿 80，master-quotes §1）。
- **簽名**：`set_term_field(source: str, field: str, value: str) -> bool`——
  回傳 `True` = 已覆寫；`False` = source 不存在（不寫入）。
- **CLI**：`glossary set <input> <term> --field <f> --value <v>` 或
  gender 快捷 flag：`--female`（= `--field gender --value 女`）/
  `--male`（= 男）/ `--unknown`（= 未知）——**三者互斥，且不可與
  `--field/--value` 并存**（Exit 2）；無快捷時 `--field + --value` 必填。

### 1.9.2 Validation & Error Matrix

| 條件 | 行為 |
|---|---|
| `field == "gender"` 且 value 非 `男/女/未知` | `ValueError("invalid_gender:<value>")` → CLI Exit 2 |
| `field == "target"` 且 value 違反語言對不變量（含日文假名/々/含日文括註、超長、控制字元） | `ValueError("invalid_term_target_rule:...")` / `("invalid_term_target_length:...")` / `("invalid_term_control_char")` → CLI Exit 2（不寫入；與 `resolve_term` 共用 `_validate_target_write`，08-26-term-write-boundary-sanitize v2 #1） |
| `field` 非 `target/reading/type/type_secondary/gender/note/extra` | `ValueError("invalid_field:<field>")` → CLI Exit 2 |
| `field == "extra"` 任意字串（含空） | 直接寫入，無值域閘（suggest 不 enforce，§1.11） |
| source 不存在 | 回 `False` → CLI Exit 1「术语不存在」 |
| gender 快捷 flag 多個 / 與 `--field/--value` 并存 | CLI 層 Exit 2（互斥檢查） |
| 無快捷且缺 `--field`/`--value` | CLI 層 Exit 2 |

### 1.9.3 交易與併發

- **`BEGIN IMMEDIATE` + commit/rollback**（store.py 既有事務慣例）——覆寫與
  讀取在同一事務內，防兩個連接基於舊快照決策（trellis-check 2026-08-16 修：
  原實作無事務包覆，set 與 get 分離會讓併發連接看到半覆寫狀態）。
- **gender 下游注入**：`GlossaryTerm.gender` 由既有 glossary 通道注入翻譯
  prompt（prompts.py:631-632），set 覆寫後生效。

### 1.9.4 失效語意（主上接受的手動觸發）

- **glossary 不在 nlp_digest 內** → set 後**不自動觸發重譯**；CLI 提示
  「请手动重跑受影响章节使修改生效」（主上接受手動）。不得為此新增 digest
  掛鉤（Q6 決策：glossary 不在 nlp_digest 內 → 不自動觸發，主上接受手動；
  設計 §1.7 Q6 原話脈絡）。

---

## 1.10 GlossaryStore 構造無 DB 副作用（2026-08-31，oracle P0-1）

> 來源：oracle 審查 P0-1——`GlossaryStore.__init__` 曾無條件執行
> `DROP TABLE IF EXISTS translation_memory`，Review 只讀路徑（`review_workflow.py:685-700`）
> 也構造此 store，導致 Review 可改庫並永久刪表。

- **契約**：`GlossaryStore()` 構造**不得有 DB 寫入副作用**。表結構建立用
  `CREATE TABLE IF NOT EXISTS`；遺留表清理走**顯式一次性遷移**（如 `migrate` 命令或
  手動 SQL），不得藏在 `__init__`。
- **理由**：Review 路徑是只讀語義；構造函式是熱路徑（每次 CLI 命令都 new 一個 store），
  藏 DROP 在構造裡 = 隱式改庫。
- **實證**：`state/全人類が.../glossary.db` 中 `translation_memory` 表已無引用，
  舊 `__init__` 的 DROP 是 legacy 清理殘留。

---

## 1.11 extra 欄 term 級落地（2026-09-30，D7；schema 變更強制 7-section）

### 1. Scope / Trigger

- extra 從 ner-occurrence metadata（`nlp_dict.manual.json`＋csv reviewed 行，per-occurrence）升 term 級 SSOT——ACTION 方向碼與 combobox 寫入需要 DB 家（`DISTINCT extra WHERE type=?` 無源則下拉只剩預定義）。
- occurrence 級 extra 保留（`review_loop` ner 寫入不動）；兩級並存：term 級=裁決值，occurrence 級=標註值。

### 2. Signatures

- `_add_col_if_missing("extra", "TEXT")`（store.py 遷移段，與 gender/type_secondary 同模式）；舊庫開庫自動長欄。
- `GlossaryTerm.extra: str = ""`；`from_row` 缺欄相容 `(row["extra"] or "") if "extra" in row.keys() else ""`。
- `upsert_term` 四路徑穿透（INSERT／non-manual UPDATE／provisional／merge-COALESCE）；`set_term_field` 白名單加 `extra`。

### 3. Contracts

- 讀：一律 `or ""`；空 extra 合法（多數術語無 extra）。
- validation 維持 permissive：extra 無值域閘（suggest 不 enforce——combobox 預定義是提示，不是校驗）。

### 4. Validation & Error Matrix

| 條件 | 行為 |
|---|---|
| 任意字串寫 extra（含空） | 直接寫入 |
| 舊庫無 extra 欄 | 開庫自動 `ADD COLUMN`，讀回空串 |

### 5. Good / Base / Bad Cases

- Good：`set_term_field(src, "extra", "female_to_male")` → 讀回一致。
- Base：無欄舊庫開庫→自動長欄→round-trip。
- Bad：方向值塞 `gender`（D1 反轉教訓：屬性欄不塞關係值，已 revert）。

### 6. Tests Required

- 遷移測試：無欄舊庫→長欄→round-trip＋`set_term_field`（`test_glossary.py`）。
- `GlossaryTerm` 缺欄相容斷言。

### 7. Wrong vs Correct

```python
# Wrong：關係值進屬性欄（2026-09-30 已 revert）
set_term_field(src, "gender", "male_to_female")
# Correct：關係走 extra，gender 守純值域 男/女/未知
set_term_field(src, "extra", "male_to_female")
```

### Design Decision：subtype 高熵唯一歸位（2026-09-30，D8/D9）

- 同一 subtype 只歸一 primary（16 庫 DISTINCT 實證）；循環詞（body／loanword／idiom／physical_action）不進預定義；同義合併（sound_effect→onomatopoeia）；錯配 13 組見 parent task `research/pairing-review.md`，由 `subtype_remap.py`（dry-run／.bak／冪等）執行。
- gender 守純值域 `男/女/未知`；ACTION 方向僅人工寫 extra，LLM 不教（extra 零校驗，防幻覺入庫，D10）。

#### 1.8.4.10 refine note 雙軌契約（短落地注進庫 / 長 rationale 僅展示，2026-09-27 task `09-27-refine-apply-fix`）

> 背景：refine 研究→確認後術語庫無變化（conflict 保護 + rationale 從不入庫），
> 且無長度閘的長 `note` 全進庫污染翻譯上下文。主上定案：note 硬截斷仍入庫
> （完整推理留在 rationale，無信息丟失）。

##### 1. Scope / Trigger
- 觸發：改動 `refiner.apply` / `GLOSSARY_REFINE_*` prompt 的 note/rationale 語意 / `refine/apply` web handler 的工作。

##### 2. Signatures
- `refiner.NOTE_MAX_LEN = 64`（refiner.py，**獨立於** SSOT 鍵 `_MAX_TERM_LEN`——語義不同，勿合併）。
- `Refiner.apply(store, suggestion, chapter=None)` 簽名不變；內部 `suggestion.note[:NOTE_MAX_LEN]` 後組 `GlossaryTerm`。CLI（`cli.py:2155`）與 web 共用，靜默截斷。
- `POST /refine/apply` 可選 `note_only: bool`（缺省 false）：true 且庫內有既有條目 → handler 把 `target` 對齊 `existing.target` 強制走 `upsert_term` unchanged 合併分支（只寫 reading/gender/aliases/note）；響應加 `note_truncated: bool`（原始 proposal note 超長即 true）。
- `Refiner.research` 輸出不截斷（提案卡所見即所得）；截斷只發生在寫庫側。

##### 3. Contracts
- **note 雙軌**：短落地注 `note`（≤64，進庫供 translator prompt `備注:` 行）；長理由 `rationale` 僅提案卡展示、永不入庫（`Refiner.apply` 不讀 rationale）。
- **LLM-OUTPUT-PRESERVATION 邊界**：`NOTE_MAX_LEN` 截斷屬「寫庫側收斂 + `note_truncated` 警告無信息丟失」——rationale 保留完整推理，與 analyzer 長度閘丟整條角色不同類；prompt 層規約 note≤64 + rationale 長理由（不新增 prompt 單元測試，靠既有回歸）。
- **ValueError→400**：web handler 對 `refiner.apply`+`set_keep` 包 `try/except ValueError` → 400 `{error:<code>}`；CLI 路徑維持不捕獲（Typer exit 1）。409 stale 零寫入語義不變。
- **note_only 空既有 target**：既有條目 target 為空（source_only）時 unchanged 分支不可達（refiner origin 禁空 target）→ 400 可讀錯誤；該情境走衝突裁決（resolve/adopt）而非 note_only。
- **原語保留（2026-09-28 task `09-28-frontend-missing-orig-spelling`）**：`Refiner.apply` 在截斷前調 `_carry_orig_spelling(existing.note, suggestion.note)`——新 note 無 `原語:` 且既有 note 有 → 抽既有 `原語:` 片段（自 `原語:` 起、至最早 `；/。/，/,/換行/末尾` 止，取最早分隔位置）前置：`(frag + "；" + new)[:NOTE_MAX_LEN]`，`原語:` 恒在首、截斷砍不掉它。新已有 → 不雙寫；新舊皆缺 → 仍走硬閘拒收（`missing_orig_spelling` 不動）。prompt 零改（LLM 不可靠，代碼兜底唯一）。

#### 1.8.4.9 glossary-refine 提示詞富化契約（alias group / ruby 上下文 / 書級 scope，2026-09-20 task `09-20-glossary-refine-enhance`）

> 背景：refine 原只抓 `build_occurrence_context`（kanji 出現文脈）；用戶要求同時注入
> (1) alias group（canonical + 各 alias）供 LLM 做區分翻譯、(2) 章節中作者讀音形式（ruby）、
> (3) 書級 scope（R-18+ 等）。設計經多輪校正：alias group 來源 = `analysis.json`
> `characters`（非 glossary.db 反查，db 無 `alias_to` 欄）；reading 上下文取自章節 source 的
> `〘kana〙` ruby 標記（非 glossary.reading 欄，該欄不準）；書級 scope 取自 `analysis.json`
> 頂層 `content_rating/genre/tone`（非新增 config 欄）；refine 為**單 leaf 定向**，組只作上下文。

##### 1. Scope / Trigger
- 觸發：改動 `glossary refine` CLI / `glossary-refine` web / `refine/research`、或 `Refiner.research` / `GLOSSARY_REFINE_*` prompt 的工作。

##### 2. Signatures
- `Refiner.research(self, source, existing_entry_context="", store=None)`（`refiner.py:49`）——新增 `store: GlossaryStore | None = None`；提供時從 `analysis.json` 取 alias group 與書級 scope 富化 prompt；`store=None` 行為等同改前（單條 refine）。
- `build_ruby_context(run_dir, term, *, max_hits=1) -> str`（`nlp/grep.py`）——掃候選章節段，回首個 `term in strip_ruby_markers(seg.source) and "〘" in seg.source` 的段（含 ruby）；無 → `""`。
- `_character_group(analysis, term) -> list[str] | None` / `_book_scope_text(analysis) -> str`（`refiner.py`）——純函數，從 `analysis.json` 取組與 scope。

##### 3. Contracts
- **alias group 來源 = `analysis.json` `characters`**（SSOT）：找 `c["source"]==term or term in c["aliases"]` → `[c["source"]] + [a for a in c["aliases"] if a != c["source"]]`；無命中 → `[term]`（單條）。**禁止掃 glossary.db 反查 canonical**（glossary.db 無 `alias_to` 欄；canonical 映射只在 analysis.json）。
- **ruby 上下文**：`build_ruby_context` 復用 `grep_term` 取候選章節，段需同時含 term（ruby 去除後）與 `〘` ruby 標記；回傳含 `〘kana〙` 的原文段。**不用 `glossary.reading` 欄**（該欄不準）。
- **書級 scope = `analysis.json` 頂層 `content_rating`/`genre`/`tone`**：組成 `$book_scope` 注入 system prompt 的獨立【書級設定】塊。**不新增 config 欄位**；`analysis.json` 缺欄 → `""`（塊省略）。
- **persona 不動**：`GLOSSARY_REFINE_SYSTEM` 保留原 `$tgt_label 語用學` / `$tgt_label 文學語感`；`$book_scope` 只進【書級設定】塊，**不**替換 persona、不 fallback「輕小說」。
- **單 leaf 定向**：refine 輸出仍為單一 `target`（寫 `--source` 這個 leaf row）；組僅作上下文，LLM 被要求「在 $book_scope 語境下為本 leaf 產 high-entropy、能與組內其他成員區分的專屬譯名」。**不**回 `alias_targets`、**不**寫全組 row；per-alias 譯名由「逐 leaf refine」達成。
- **繁體硬規**：system prompt 增「僅台灣繁體中文、嚴禁簡體中文」規則（根因：`config.target_lang="zh"` → `tgt_label="中文"` 曾致 LLM 產 zh_CN）。

##### 4. Validation & Error Matrix
| 條件 | 行為 |
| --- | --- |
| `analysis.json` 無 `characters` 或 term 不在任何 character | group=`[term]`，單條 refine（無 alias 塊） |
| `analysis.json` 缺 `content_rating/genre/tone` | `book_scope=""`，【書級設定】塊省略 |
| 章節無含 term+ruby 的段 | `reading_occurrences=""`，無 ruby 塊 |
| `store=None` | 等同改前（無 group/ruby/book_scope 富化） |
| `research` 回傳 `source != term` 或空 target | 回 `None`（既有身份守衛不變） |

##### 5. Good / Base / Bad Cases
- Good：`glossary refine All.epub --source 柊木さん` → prompt 含 alias group（柊木静音+其 aliases）、書級設定（R-18+…）、ruby 段（若有）、繁體規則；persona 仍含「語用學」。
- Base：無 analysis.json 命中的 term → 單條 refine，prompt 與改前一致。
- Bad（設計否決項）：用 `glossary.reading` 當 ruby 上下文（不準）；掃 db 反查 canonical（無 alias_to）；回 `alias_targets` 寫全組（refine 應單 leaf）；用 `$book_scope` 替換 persona（persona 須保留）。

##### 6. Tests Required
- `tests/test_refine_alias_group.py`：`_character_group` / `_book_scope_text` 純函式；`build_ruby_context` 對有 ruby 的 term（如 梅屋敷櫻子）回含 `〘` 段；`Refiner.research` prompt 含 alias group / R-18+ / ruby / 繁體規則 / persona 不動。

##### 7. Wrong vs Correct
#### Wrong
```python
# 用 glossary.reading 當讀音上下文（該欄不準）+ 掃 db 反查 canonical（無 alias_to 欄）
occ = build_occurrence_context(run_dir, term.reading)   # reading 不準
group = [t.source for t in store.all_terms() if term in t.aliases]  # db 無 alias_to，反查不可靠
```
#### Correct
```python
# alias group 來自 analysis.json；ruby 來自章節 source 的 〘kana〙
group = _character_group(_load_analysis(run_dir), term) or [term]
ruby_block = build_ruby_context(run_dir, term)   # 章節含 term+ruby 的首段
book_scope = _book_scope_text(_load_analysis(run_dir))  # content_rating/genre/tone
```

---

## 2. 呼叫點與失敗語義

| 呼叫點 | 傳參 | 失敗處理 | 理由 |
|---|---|---|---|
| `extractor.extract_and_store`（extractor.py:304） | `source_text=source_text, origin="extractor"` | `except ValueError: continue`（extractor.py:305-306）——**跳過該 term，不 abort** | 自動化批次：單一 term 不合法不應中斷整章抽取 |
| `refiner.apply`（refiner.py:89） | `origin="refiner"`（無 source_text） | 不捕獲，`ValueError` 向上傳出 `glossary_refine`（cli.py:880 呼叫點無 except，僅 `finally: glossary.close()`，cli.py:887-888），由 Typer 預設處理 → exit 1 | 互動命令（人工在 loop）：資料格式錯誤應明確失敗 |

## 1.11 nlp-fix pack 匯出/匯入契約（reviewed_only 預設 + 冪等回放，2026-09-11 task `09-11-nlp-fix-export-reviewed`）

> 來源：用戶書 `glossary.db` 含 FOREIGN_LANG 條目（セミフレアパンツ / NTR）缺 `原語:` 硬閘欄位；
> 舊 `import_pack` 對「已存在 db 的 term」仍走 `validate_term_claim(writer="manual")`，撞
> `missing_orig_spelling` → 整批 `skipped` 漲，export→import 不冪等。另 `nlp-fix export`
> 舊行為匯出全量（含 `status=retired` + 未審 analysis 原始抽取），不符合「reviewed 檔往返」語意。

### 1.11.1 Scope / Trigger
- Trigger：跨 session / prompt 更新後回放 `nlp_fix_pack.csv`；同書 double-import 必須不變（冪等）。

### 1.11.2 Signatures
```python
# glossary/export.py
def export_candidates(
    glossary: "GlossaryStore",
    source_path: Path,
    origin: str,
    filename: str | None = None,
    *,
    reviewed_only: bool = False,   # keyword-only，位於 filename 之後
    **kwargs,
) -> Path: ...

# cli.py
def nlp_fix_export(
    book: str,
    all_terms: bool = typer.Option(False, "--all", help="含 retired + 未審 analysis"),
) -> None:
    export_candidates(..., reviewed_only=not all_terms)

# nlp/fix_io.py — import_pack 普通行回放
gt = get_term(term)
if gt is not None:
    upsert_term(gt)                      # 命中 db：跳過 validate_term_claim，直接冪等 upsert
else:
    validate_term_claim(writer="manual") # 未命中：完整校驗
    upsert_term(gt)
```

### 1.11.3 Contracts
- **export `reviewed_only=True`（預設，`nlp-fix export` 不帶 `--all`）**：
  - db 迴圈：跳過 `status == "retired"` 的 db 條目。
  - analysis 迴圈：key 不在 `seen` 且**無審查信號**（`target` 空 且 `status` 空 且 `keep != 1`）→ 視為純未審原始抽取，丟棄。
  - `no_db` 段：始終追加（手動聲明視為已審）。
- **export `reviewed_only=False`（`--all`）**：含全量 db（含 retired）+ 全部 analysis 行 + no_db。
- **import 冪等**：db 已存在 term → 跳 `validate_term_claim` 直接 `upsert_term`，故 FOREIGN_LANG 缺 `原語:` 也能回放（不漲 `skipped`）；未存在 term 才走完整 `validate_term_claim(writer="manual")`。

### 1.11.4 Validation & Error Matrix
| 條件 | 行為 |
|---|---|
| export：db `status=retired` + `reviewed_only=True` | 跳過，不進 pack |
| export：analysis 純未審（無 target/status/keep） | 丟棄 |
| import：row term 已存在 db | `get_term` 命中 → 跳 validate → `upsert_term`（冪等） |
| import：row term 不存在 db | `validate_term_claim(writer="manual")` → 失敗則該 row `skipped` |

### 1.11.5 Good / Base / Bad Cases
- Good：`nlp-fix export`（預設）→ 僅已審 term；`nlp-fix import` 回放 → `skipped=0`。
- Base：`--all` 匯出含 retired；舊腳本依賴全量需顯式加 `--all`（見 PRD R1）。
- Bad（舊）：`import` 對 FOREIGN_LANG 已存在 term 再跑 `validate` → `missing_orig_spelling` → `skipped` 漲，不冪等。

### 1.11.6 Tests Required
- `tests/test_nlp_fix_io.py`：
  - `TestExportReviewedOnly`：retired 被排除 / 無審查信號 analysis 丟棄 / no_db 保留 / `--all` 含 retired。
  - `TestImportIdempotentForeignLang`：已存在 FOREIGN_LANG 缺 `原語:` → 0 skipped；不存在 → 走 validate。

### 1.11.7 Wrong vs Correct
#### Wrong
```python
# 舊 import：無論是否存在都 validate → FOREIGN_LANG 缺原語被拒
validate_term_claim(gt, writer="manual")
upsert_term(gt)
```
#### Correct
```python
gt = get_term(term)
if gt is not None:
    upsert_term(gt)                  # 已存在：跳過 validate，冪等
else:
    validate_term_claim(gt, writer="manual")
    upsert_term(gt)
```

- extractor 的 target 出現性驗證在**更早**的 deterministic gate（extractor.py:149-154）：`source_matches_text(source, source_text)` 與 `source_matches_text(target, target_text)` 任一不命中 → `continue`。這是 P1-5 的落地，**只驗證出現性（occurrence），不驗證映射正確性（mapping）**——固定 seed/人工 resolve 才是權威 mapping 來源（oracle §2 row 7）。
- refiner 的 `research(source, existing_entry_context="")` 另有一道身份守衛（refiner.py:46-63）：參數 `source` 即 CLI 指定的 glossary PK term；模型回傳的 `source` 必須等於它（source 是 glossary PK，模型不得藉輸出換掉），否則回 `None`。（原 `research(term, existing)` 已 rename——參數語意是 glossary PK source，不是 LLM 提出的 term；`existing_entry_context` 為既有條目的可讀摘要。）

### 2.1 書級風格上下文注入契約（2026-08-24，style-context-injection 任務落地）

> 讓題材/分級意識貫穿術語生產與標題翻譯（例：校園題材「○○君→○○同學」）。
> **決策**：per-term 語義 scope **不做**（主上 2026-08-24 定案 A）——術語應用維持
> 純字面匹配，全書一致譯法靠「生產時 prompt 指令 + 字面匹配」即可。

- **風格單漏斗**：`Analyzer.style_brief()` 是唯一風格簡報出口，現含 `內容分級：<content_rating>` 行（analyzer.py:904-905，缺欄位靜默跳過——向後兼容舊 analysis.json）。content_rating 此前是死欄位（僅 schema + 落盤、零消費點），經此修復惠及 style_brief 全部 6 個消費方。
- **glossary 抽取注入**：`extract(source_text, target_text, existing, *, nlp_annotations=None, style="")` 與 `extract_and_store(..., style="")` 新增 `style` 參數，預設 `""`（向後兼容）；穿透鏈 orchestrator `_translate_chapter(style)` → `_extract_batch_glossary(style=style)` → `extract_and_store` → `extract` → `glossary_extractor_user` `$style`。空串時輸出與未注入一致。
- **標題翻譯注入**：`title_translator_user` 新增 `$style`/`$digests` 佔位符；digests = 每標題所屬章的 N-1/N/N+1 章 `chapters/chN.json meta.source_digest`（源文梗概，翻譯前由 `_build_understanding` 全量生產，故標題翻譯時必然可用），缺章/`book_understanding` 關閉 → 空串 fallback。
- **不動**：`_align_with_first_occurrences`/`glossary_history_user`（fast tier 字面對齊無需風格）、`seed_glossary`、store.py 匹配引擎。

---

## 3. Oracle 駁回範圍（禁止模式）

> 來源：oracle 高階審查（research/oracle_high_end_review.md §2 row 4、§3.3）、prd.md Rejected Findings A-framework、handoff 0811_0133 §3。**未來 AI 不得在本任務範圍重新引入。**
> ⚠ **2026-08-11 對帳更新**：§3 原文曾把「schema_version / source_digest / 正式 record」整包列為駁回，易誤導後續 AI 以為 sidecar 契約不存在。實際：**正式 record class 與單一 evidence renderer 被駁回**，但 **三欄位 sidecar 契約已由 `r18-resume-nlp` 以最小形式落地**（[定]，見下「已落地邊界」）。被駁回的是「過度設計」，不是「校驗」本身。
> ⚠ **2026-08-13 T05 裁示更新（主上 2026-08-13 四項裁示，已落地 [定]）**：
> 本段由 T05（`08-13-T05-sidecar-contract`）落地後重寫為完整決策軌跡——先前
> 只寫「已移除 [定]」一行，被主上批評為 low entropy（主上原話 2026-08-13：
> 「You always summary my context into low entropy text. you bad always.」）。
> 完整推理鏈如下；契約 SSOT 見 `flow-diagrams.md`「附：已定型 sidecar 契約」
> T05 標記段。
>
> **主上原話（兩處，非轉述）**：
> - 「**不要 json schema version**」——對 sidecar `schema_version` 欄位的直接
>   裁示（prd.md Requirement 1；flow-diagrams.md sidecar 契約段亦引）。
> - 「**index 系統要全系統一致**」——對 sidecar segments 與 chapter JSON
>   segments 結構不一致的直接裁示（prd.md Requirement 3；flow-diagrams.md
>   「T05 index 同構契約」段）。
>
> **決策軌跡（選了什麼 / 否決了什麼 / 為什麼）**：
> - **選：移除 `schema_version`**。原因：v12 已定「V1 不遷移」（confidence/
>   provenance 留 corrections，sidecar schema 永不 bump）——`schema_version`
>   是**零讀者欄位**（沒有消費者讀它做版本判斷），留著只是假裝有版本管理。
> - **選：移除 `source_lang`**。原因：**零讀者**，與 `analyzer_id` 隱含重複
>   （分析器身分已含語言，`analyzer_id` = 實際模型名，`"<mtl>"` 系列）。
> - **選：runner 改遍歷 `chapter.segments` 全量（含空段）**，使 sidecar
>   segments 與 chapter JSON segments 同構（同長、同序、同 index）。原因：
>   舊實作遍歷 `chapter.text_segments`（過濾空段後子集），sidecar 數組位置 ≠
>   `segment.index` 值——消費端若用數組位置配對會錯位（主上裁示 index 一致）。
> - **否決：保留 schema_version 當「輸出契約版本」**。代價：v12 定案後
>   schema 永不 bump（V1 不遷移），bump 了也沒有消費者遷移邏輯；留 = 假版本
>   管理，違反主上「不要 json schema version」。
> - **否決：改 `source_chapter_digest` payload**。代價：改遍歷不改變任何
>   segment 的（index, source）對，digest 對同一章**逐 byte 不變**；若改 digest
>   反而觸發全書重標註（違反 Rerun 不影響硬約束，design.md §2 對抗性審查）。
> - **否決：移除觸發既有檔重跑**。Rerun 不影響是硬約束——含/缺舊欄位的
>   既有檔一律仍判有效（見下「契約細節」）。
>
> **對抗性論證（index 同構後的連帶語意，design.md §2 逐一審查）**：
> - `source_chapter_digest`（runstore.py:34-49）：text_index =
>   `enumerate(chapter.text_segments)` 過濾後序，與 segment 一一對應——**不動**
>   （digest 對同一章逐 byte 不變，既有 sidecar 不失效、不重跑）。
> - `refine.py:98-123` `annotate_text_indices`：text_index = 該 index 值在
>   `text_segments` 中的位置——**依 index 值查序，禁用數組位置**；改全量後
>   空段（index 不在序列中）不注入 text_index。T05 前若以 sidecar 數組位置
>   推 text_index 會錯位——此為全任務唯一非機械變更點，已以測試釘住。
> - `ledger.py:28-30` occurrences 雙 key：`text_index`（text_segments 過濾後序）
>   + `segment_index`（chapter JSON 原始 index），與 `SegmentRef.ref` 同構——**不動**。
>
> **契約細節（已落地行號）**：
> - sidecar 寫入（runner.py:371-380）：payload = `chapter` / `analyzer_id` /
>   `source_digest` / `segments` / `lexical_evidence`——**無 `schema_version`、
>   無 `source_lang`**。
> - runner 全量遍歷（runner.py:362）：`for segment in chapter.segments`（含空段）；
>   空段也產條目（tok/pos/ner 空、sentences 缺省），維持同構（runner.py:360-361）。
> - 校驗（runstore.py:311-348）：`nlp_chapter_is_valid` = **source_digest +
>   analyzer_id 兩項**（runstore.py:344-347）；舊檔含 `schema_version` /
>   `source_lang` 仍判有效，不重跑（docstring runstore.py:321-326）。
> - `lexical_evidence` 定位：**保留為 glossary 參考**（extractor 專用通道，
>   `render_nlp_annotations` orchestrator.py:1596-1598）；**非 translator 參考**——
>   T09 translator 通道消費「sidecar raw segments + corrections overlay」的逐段
>   標注（v12 契約），**不是 lexical_evidence**——零 code 變更（prd.md Requirement 4）。
>
> **代價與風險**：
> - 改全量後 refine/ledger text_index 錯位風險 → 對抗性審查（見上）+ 釘住
>   測試（tests/test_nlp.py）；回滾 = 重跑 prepare-nlp（raw 非資產，主上原話）。
> - 空段破壞同構風險 → 空段守則（不跳過）+ 測試。
> - digest 誤改觸發全書重跑風險 → digest 不動（逐 byte 不變，無風險）。
>
> **警示（給未來 AI）**：
> - **不得重新引入 `schema_version` / `source_lang` 到 sidecar**（T05 已移除，
>   主上明令「不要 json schema version」；重新引入 = 違背裁示）。
> - **不得用 sidecar 數組位置配對**——一律以 `segment.index` 值配對（過濾空段
>   後位置會偏移）。
> - **不得跳過空段**——跳過即破壞同構（runner.py:362 全量遍歷是契約）。
> - **不得改 `source_chapter_digest` payload**——改 = 全書重標註（違反
>   Rerun 不影響）。
> - **`corrections.json`（ledger）結構 B 無 `schema_version`**（REDESIGN 2026-08-13，
>   主上裁示 B；v12 舊主張「ledger `schema_version` 不動、§6.3 仍查」
>   `[DEPRECATED by REDESIGN（2026-08-13）]` = historical v12）——現行校驗 =
>   `revision / refined / pos / ner_dict_tags` 四項型別（`_validate_corrections`，
>   ledger.py:146-195）；勿因 sidecar 曾移除 schema_version 而混淆。

**駁回：完整 `SourceAnalysisRecord` 正式 record class（schema_version / source_digest / language / analyzer_id / segments / lexical_evidence / 單一 evidence renderer）**：

- oracle 曾建議建立正式 persisted contract class（含 `schema_version`、`source_digest`、`language`、`analyzer_id`、segments、lexical_evidence，讀取必先驗 identity）——**被資深工程師駁回為過大**：不建 record class、不建統一 renderer、不建五合一 `load_source_evidence`。
- 其重部件正是 3 個新任務的基礎：`08-10-T02-nlp-config-params`（config-driven model selection）、`08-10-T01-r18-resume-nlp`（digest/stale policy）、`08-10-T04-nlp-sentence-split`（sentence boundary）。
- **已落地邊界（r18-resume-nlp，2026-08-11，[定]）**：只做三欄位 sidecar 附加（`schema_version`=NLP_SCHEMA_VERSION、`source_digest`=source_chapter_digest runstore.py:34-49、`analyzer_id`）+ 單一校驗 SSOT `RunStore.nlp_chapter_is_valid` + 最小 DRY 投影 `Orchestrator._load_lexical_evidence`（orchestrator.py:372-390，委託 `nlp_chapter_is_valid`，通過才回傳 `lexical_evidence`，否則 None 使 extractor 退化不注入）。使用點 orchestrator.py:1590（render_nlp_annotations）與 :1658（translate 批次）。
  - **T05（2026-08-13）更新**：`schema_version` 已移除（主上裁示，見上 blockquote）——**「三欄位」是 2026-08-11 落地時的歷史狀態 [DONE]，現行契約 = `source_digest` + `analyzer_id` 兩欄位**；`_load_lexical_evidence` 與使用點不變。
- **「被駁回的」與「已落地的」之差異**：駁回 = 正式 record class + 統一 renderer + 五合一 `load_source_evidence`（讀取+schema 驗證+identity 驗證+budget+render）；落地 = 三欄位（2026-08-11；T05 後為兩欄位）+ 一個校驗函式 + 一個 DRY 投影函式。**未來 AI 不得重新引入 record class / renderer / 五合一 helper；sidecar 校驗邏輯不得被移除或簡化；欄位以 T05 定案兩欄位為準（`schema_version` / `source_lang` 勿重新引入）。**

**其他駁回項（一律不得做）**：

- ❌ generic multi-provider annotation pipeline（一個 HanLP implementation 不足以證明多態需求）
- ❌ NLP 直接產生/寫入 R-18 target glossary（違反 D1/D4：target 仍由譯文決定）
- ❌ 為「多輪研究」加 LLM 自我辯論 loop（無外部新證據，假確定性）
- ❌ 刪除所有 request/response debug trace（可觀測性有價值；正確做法是 opt-in sensitive diagnostics）
- ❌ 為 occurrence gate 造「semantic mapping validator」（無雙語對齊真相時只能產生假安全）
- ❌ thin wrapper（<5 行）與新小 class（除已駁回的 SourceAnalysisRecord 外一律不建）

---

## 4. 已落地且驗證的相關修復（本任務同批次，供上下文）

- **P0-1 同語言守衛**：`_normalize_lang` 正規化比較（orchestrator.py:392-398），`ja` vs `ja-JP` 相等。
- **P1-1 polisher source**：`Polisher.rewrite(mode, sources, targets, *, glossary_terms, style)` 先驗等長（polisher.py:34,54,73-74）。
- **P1-2 `latest_review_covering`**：章級/全書 review 皆可取（runstore.py:333、cli.py:263）。
- **P1-3 穩定錯誤碼（含脫敏 whitelist）**：`error_record(error) -> {"code": <whitelisted reason or type(error).__name__>, "error_type": type(error)}`（trans_novel/errors.py:14-26）。`.reason` 必須匹配 `^[a-z][a-z0-9_]*$` 才採用，否則回退 `type(error).__name__`——**禁止把 raw `str(error)`/`repr(error)` 落盤或進 log**（防 secret/body/response 洩漏）。review_loop.py / orchestrator.py 的 raw `str(error)` 洩漏點已改為 `error_record(error)["code"]`。
- **P1-4 reviewer ISSUE_TYPES**：允許類型單一常數（reviewer.py:27,156-157）。
- **P1-5 extractor deterministic gate**：source/target 出現性驗證（extractor.py:149-154）。
- **`RefineSuggestion.candidates` 已刪**：refiner.py 無 candidates field；prompts.py:165/:430 的 `$candidates_json` 是 **glossary_history** 的別的東西，**勿動**。cli.py:863 用 `dataclasses.replace(suggestion, target=target)`（cli.py:12 import）取代反射 `type(suggestion)(**{...})`。

---

## 5. R-18 源文錨定意圖（設計決策——完整保留）

> 這是本任務存在的理由。任何「簡化」此意圖的改動都是回歸。

**問題**：glossary 過去是「譯文衍生」的——extractor 只看譯者實際寫了什麼，軟化詞（肉棒→勃挺）被當成真譯法快照凍結，越凍越糟（prd.md Background）。

**機制**（design.md D1/D6）：

1. `prepare --nlp` 在翻譯前用 HanLP 本地標註源文（tok+pos+ner），輸出 `state/{title}/nlp/ch{N}.nlp.json`。
2. translate 期間 `GLOSSARY_EXTRACTOR_USER` 附加 `$nlp_annotations` 段（章級聚合清單，`render_nlp_annotations` extractor.py:34-66），讓 extractor **看到源文名詞/實體**，不受譯文軟化影響。
3. extractor 仍以「實際譯文」為 target 快照（`--nlp` 不直接寫 glossary.db，target 仍由譯文決定）。
4. `validate_term_input` 的 extractor alias 規則（§1.3-d）擋住**捏造 alias** 凍進 SSOT。

**核心主張**：

- glossary 必須**源文錨定**，不是翻譯軟化。extractor 快照實際譯文為 target；`--nlp` 讓它看源文，避免被軟化譯文誤導。
- **model 軟化 R-18 身體詞（肉棒→勃挺）必須由 review 對照 glossary 糾正，不是被 extractor 靜默凍結**。全裸書驗證：glossary.db 402 條含 R-18 解剖術語，review 管線 65 條 issue 中 56 條 terminology，把軟化的「那话儿/下面/乳房」拉回「阴茎/双乳」——生成層軟化沒關係，glossary + review 會糾正（prd.md Background）。
- 保護機制不硬編碼書種：以風格指南 + 原文語域為錨（條件式），非全域「直白貼肉」（prd.md Requirement 4）。

---

## 6. corrections.json 與 nlp 標注修正迴路（v12，2026-08-12 主上定案 A）

> **REDESIGN 更新（2026-08-13，主上多輪裁示收斂，SSOT = T04 prd.md「REDESIGN
> 定稿」段）**：本節 v12 契約部分被取代——**corrections 結構改 B（頂層
> `pos` + `ner_dict_tags` 取代 `kind`）**；**NER 修正通道改走 HanLP
> `dict_tags`（移出 corrections overlay，直接落 sidecar）**；**新增 `nlp_digest`
> per-stance 失效重譯機制**。本節與 REDESIGN 衝突的 v12 舊語標
> `[DEPRECATED by REDESIGN（2026-08-13）]`；不衝突處（corrections 仍為修正
> SSOT、sidecar 只讀 raw 寫入者僅 HanLP runner、POS 走 overlay 消費端純函數）
> **保持有效**。完整 7 契約與證據 file:line 見 `flow-diagrams.md`「REDESIGN」
> 段。

> 來源：`08-10-T03-glossary-llm-loop/research/pos-llm-fix-design.md`（意圖原典，
> §8 v12 定案）。**本節是 v12 方向的核心契約，與本檔 §1-5 正交**：
> §1-5 管「詞怎麼譯」（glossary SSOT）；本節管「源文標注怎麼修」
> （**corrections.json 修正 SSOT**）。
>
> **v12 三處硬改**（主上定案 A + Oracle P0）：
> ① **sidecar = 只讀 raw baseline**（HanLP runner 唯一寫入者，永不覆寫）；
> ② pos.json/ner.json 雙檔 → **corrections.json 單檔合一**（entries 帶 `kind`）；
> ③ `apply_pos_ner_overlay` = **消費端（translate）即時純函數，不落盤**。
> 完整決策軌跡見意圖原典 §8（v10 標 DEPRECATED，v12 於 §8 追加）；舊 v9
> 契約全文保留於本節 **§6.7（DEPRECATED）**，不刪。

### 6.1 為什麼需要（第一性）

> 本節是 low-entropy 摘要段。主上 2026-08-13 全域元指令要求 high-entropy——
> 主上原話 verbatim（一字不改，含錯拼）+ 決策鏈 + 代價（master-quotes.md SSOT）。
> 摘要只保留為導覽，**因果與動機以原話為準**，勿把下述 blockquote 壓回單行結論。

- 源文 POS/NER 標注錯（HanLP 對 R-18 語料不可信）→ 譯文錯。主上不懂 JA、只看
  最終 ZH 譯文（C3）→ 需要「譯文錯誤 → 源文標注修正 → 重譯」回饋迴路。
- 主上 6 步規格（原話，意圖原典 §0.3）：`prepare-nlp`（HanLP 標注 + LLM 修正 POS）
  → `translate`（直接吃標注）→ 主上 review 譯文 → `review-nlp`（範圍 refine
  POS/NER + confidence 覆蓋）→ `translate` 重譯。
- **底層約束 C1-C6**（意圖原典 §0.2）：不信任 LLM or NLP（2026-08-14 主上修正，
  原「不信任本地 LLM」為語病——信任綁機制不綁 provider）/ 不信任 HanLP 標注 /
  主上只看譯文 / LLM 不審譯文 / fixer 全自動 / 低 confidence 走 COMMENT 機制。
- **價值排序（主上原話）**：NLP(60) < LLM auto-fix(80) < **主上續修(100)**。
  HanLP 快、便宜、本地、可隨時重跑——**raw 不是資產，貴的是 LLM（cloud）**；
  設計核心 = 讓主上續修順暢（`--show-low` 列低信心項 → 主上手改
  corrections.json，同 glossary resolve 精神）。

**主上原話 verbatim（SSOT = `master-quotes.md`）**：

> **§1 價值排序（所有設計的地基）**［master-quotes §1，HANDOFF_0812_1738 §1.1-1.2, §1.7］
> 「HanLP 跑一次很貴（模型推斷）=> no true。LLM 跑才貴。為什麼我要引入 nlp，就是他
> 很快，還比較好。fuck you」
> 「nlp，就是很快，還比較好，但又沒有那麼好 60 分而已。重新設計一次。以 nlp 為主，
> LLM auto fix 為輔。NLP 初稿一點都不重要。LLM REVIEW 修過才 80 分，我還能續修才
> 重要，才 100 分。」
> 「我高估了機器的品質」

> **§2 引爆點：斷句不重譯 = 假閉環（T04 REDESIGN 起因）**［master-quotes §2，HANDOFF_0813_1708 §1.1］
> 「等等，我不懂 ja，所以我只能看譯出來的 zh_TW 對照上下文，猜測是不是譯錯了。
> 所以回來修正 ner，來重跑整個 PIPELINE。當然要重譯。改了斷句，不重譯，如何
> apply new NER & new zh_TW OUTPUT?」
> 「當然，要避免全書重翻，但是要確保修正 ner 後有改斷句的 chapter 要重譯吧」

> **§10 EOS 延後 / --sentence 定位（6 步規格 + 定案 1A+1B）**［master-quotes §10，T04 prd 主上原話段 / meta prd 定案］
> 「Use `review-nlp` command to review/refine POS /NER by chapter or by stance with
> arg to override confidence level upper.」
> 「by stance = by sentence + by paragraph 都要」

**「譯文錯 → 標注修正 → 重譯」引爆鏈（因果，勿斷）**：
主上不懂 JA（C3，只看 zh_TW 對照上下文）→ 譯錯只能猜測源文標注錯 → 修正標注
（review-nlp refine POS/NER）→ **必須重譯改到的 chapter**（§2：改了斷句不重譯，
「如何 apply new NER & new zh_TW OUTPUT?」）→ 但**避免全書重翻**（只重譯失效
窗口，REDESIGN 契約 6 `nlp_digest`）。**設計決策由此而生**：raw 不是資產 →
修正後標注要能持久（corrections SSOT）、修正後要能觸發重譯（digest 失效鏈）。

### 6.2 corrections.json（修正 SSOT，[定]）

> **[DEPRECATED by REDESIGN（2026-08-13，主上裁示 B）]**：本條結構（entries
> 帶 `kind`、POS+NER 合一）為 v12 契約。REDESIGN 改為**結構 B**——頂層
> `pos` + `ner_dict_tags` 取代 `kind`；**NER 移出 corrections entries**（改走
> HanLP `dict_tags`，`ner_dict_tags` 為 dict_tags 形狀：N-gram tuple key +
> 等長 BMESO tuple value）。現行結構與例見 `flow-diagrams.md`「REDESIGN · 契約 5」。

- 位置：`state/<book>/nlp/corrections.json`（**單檔，POS+NER 合一**，取代 v9
  pos.json/ner.json 雙檔；REDESIGN 後 NER 走 `ner_dict_tags` 頂層 key，不再走
  entries；每書一本，沿 glossary.db per-book 模式）。
- 結構（v12）：`{schema_version:1, revision:N, refined:{chapter:{kinds, revision,
  source_digest, updated_at}}, entries:[{kind, target, from, to, occurrences
  [{chapter,text_index,segment_index,token}], scope(global|local), confidence,
  comment, source, updated_at}]}`（完整契約見 `flow-diagrams.md` v12 圖 2）。
- **REDESIGN 結構 B**：`{"revision":7, "refined":{...}, "pos":[{target,to,from,
  occurrences,scope,confidence,comment}], "ner_dict_tags":[{"tokens":["前詞1",
  "前詞2","秀一くん"],"tags":["O","O","S-PERSON"]}]}`——`pos` 走 overlay 消費；
  `ner_dict_tags` prepare-nlp 注入 MTL ner task（`pipe.tasks["ner/..."].dict_tags`）。
  **載體（on-disk JSON）**：`ner_dict_tags` 用 list-of-objects（`[{tokens, tags}]`），
  load 時轉 `dict[tuple[str,...], tuple[str,...]]` 供 HanLP 注入（T06 職責）；API 層
  tuple dict 表示（HanLP `dict_tags`）見契約 3——`{('前詞1','前詞2','秀一くん'):
  ('O','O','S-PERSON')}`，兩者互為表示，勿混淆。
- **與 glossary.db 的關係：零耦合**。corrections 不 import glossary store、不
  寫入；glossary 仍只由 extractor/refine/resolve/seed 寫入（§Overview + §3
  治理不變）。v3 曾設計的「glossary 錨點增量同步」已作廢。
- **sidecar = 只讀 raw baseline**：`nlp/ch{N}.nlp.json`（V1，[定]）寫入者
  **僅 HanLP runner**；apply_fixes / overlay / review-nlp **不得寫**。
  confidence/provenance 永不寫 sidecar（Oracle #1：V1 schema 不遷移）。
- **refined[chapter] 綁 source_digest（P1-2）**：LLM refine 冪等以
  kinds + source_digest **全匹配**判斷；源文變更（HanLP 重跑 sidecar、digest
  變）→ 舊 record 不匹配 → LLM refine 重跑；缺 digest 的舊 record 亦視為
  未 refined（`ledger.is_refined` / `mark_refined`）。
- **NER from 必填（P1-1）** [DEPRECATED by REDESIGN（2026-08-13）：NER 改走
  HanLP `dict_tags` 通道（無 kind、無 from；longest-prefix-matching 純覆寫，
  tagger.py:185-191），不再走 corrections entries overlay。]：NER 修正只能改
  **既有 span 的型別**（不能新增/刪除 span——span 邊界無法僅憑 token index
  重建）；`from:null` 由 `RefineOutputError` 拒絕，prompt 亦不再聲稱
  from:null 可修 false negative。
  NER label space = sidecar 現有 msra **span 標籤**（PERSON / LOCATION /
  ORGANIZATION / DATE / TIME / GPE，實測 HanLP 輸出），**不是 BIO token
  標籤**（B-ORG/I-ORG 不得使用）。

### 6.2.1 Legacy NER migration policy（[REDESIGN 2026-08-13 主上裁示]）

> ⚠ **共享 migration decision record（高熵契約）**：本段與 `flow-diagrams.md`
> 「契約 5.1」、`T05 prd.md`、`T06 prd.md`、`meta design.md` **共用同一份
> migration 決策表**——主上原話 + P0-2 審查 → 否決自動猜 → T05/T06 分工 →
> 資料不丟代價。**不得各自壓縮成單行結論**（主上 2026-08-13 元指令：低熵壓縮 =
> 壞）。任何一檔改 migration policy，四檔同步。

> **來源**：審查報告 P0-2 / P1-7（`08-11-T05-nlp-lexicon/research/
> review-2026-08-13-prd-design.md`）+ 主上 2026-08-13 定案。**舊 `entries`
> 帶 `kind=ner`（v12 schema）無法由 T05 獨立轉成新 `ner_dict_tags`**：舊 entry
> 只存 `target/from/to/occurrence`，缺 N-gram 上下文；新 dict_tags 需
> `2 prefix + target`（或 `target + 2 suffix`）N-gram（結構 B，§6.2）。
> 此為 REDESIGN migration 契約，取代「轉為或捨棄」類未定規則。

**主上反空想裁示原話（本 migration「會壞」聲稱的實證基準，SSOT = master-quotes §9）**：

> 「空想的 error 沒資格參與決策。找出實際 ja -> zh_TW 會錯的例子出來，無論是你掰
> 出來的，或是現在我拆的書中有的。這不是 coding，我不該相信你們的空想。找出來，
> 我才決定。」
> （2026-08-13 13:36，msg_ff99ee038；本 task 所有「會壞」聲稱的實證基準——324 段
> join-fail、C' 5/5 實測皆由此裁示而生）

**決策鏈（選了什麼 / 否決了什麼 / 為什麼，勿精減）**：
1. **P0-2 審查**：發現舊 `entries`（`kind=ner`）缺 N-gram 上下文，無法安全轉
   新 `ner_dict_tags`（後者需 `2 prefix + target` N-gram）。
2. **否決「自動猜 N-gram」**：缺 sidecar 出處時猜 = 空想，違反主上「不該相信
   你們的空想」——**否決**。代價：fail-fast 報錯 `invalid_corrections:
   legacy_entries_requires_manual_migration`，不靜默轉換。
3. **否決「或捨棄」舊 NER 修正**：資料不丟（先落遷移清單）——**否決捨棄**。
   代價：migration 需要 T06 sidecar-assisted 人工 review，非全自動。
4. **T05/T06 分工**：T05 = 資料層（load fail-fast + 落清單，migration 不在此）；
   T06 = 命令層（讀清單 + sidecar 重建 N-gram + 人工 review + 寫入）。執行權在
   T06，不在 T05——T05 無 sidecar 讀取能力，不能重建 N-gram。

**定案 policy（主上 2026-08-13，最高優先）**：

- **T05（資料層，load 層級）**：`load_corrections` 遇舊 `entries`（`kind=ner`）
  → **fail-fast 報錯**，錯誤碼 `invalid_corrections:
  legacy_entries_requires_manual_migration`；**不自動猜 N-gram**。同時把舊
  `entries` 落成**遷移清單** `state/<book>/nlp/legacy_ner_migration.json`，
  每條含 `chapter / text_index / segment_index / token` 出處（雙 key 與
  `SegmentRef` 同構，與 §6.2 occurrences 定位一致），**資料不丟**。
- **T06（命令層，能讀 sidecar）**：讀遷移清單 + sidecar，在 occurrences 位置
  重建 `2 prefix + target` N-gram，產候選 `ner_dict_tags` → **人工 review 後
  寫入**（進 corrections `ner_dict_tags`，結構 B）。migration 執行權在 T06，
  不在 T05。
- **禁止**：① 任何**無 sidecar 出處**的自動 N-gram 轉換；② **「或捨棄」舊
  NER 修正**——資料不丟，先落遷移清單，migration 由 T06 sidecar-assisted 進行。

**與結構 B 的關係**：遷移清單是舊 `entries`→新 `ner_dict_tags` 的中介產物；
`ner_dict_tags` 形狀（list-of-objects `[{tokens, tags}]`，load 轉 tuple dict）
見 §6.2 與 `flow-diagrams.md` REDESIGN·契約 5。load 層唯一識別舊 schema 的
訊號 = `entries` 帶 `kind`（v12）；結構 B 頂層 `pos` + `ner_dict_tags` 不含
`entries`/`kind`（§6.3 load_corrections 嚴格校驗語）。

### 6.3 套用規則（prepare-nlp 與 review-nlp 共用，全自動 C5）

- confidence ≥ 門檻（config `confidence_upper`，default 0.9；`--confidence X` 覆蓋）
  → 寫 corrections（upsert，revision+1；**REDESIGN 結構 B：同 `(target, scope,
  occurrence)` 衝突** → 高 confidence 勝，低者記 comment——v12 的
  `target+kind+occurrence` 語已隨 `kind` 移除）
- confidence < 門檻 → 留 corrections 帶 key，**不套用**（`review-nlp --show-low`
  掃描，COMMENT 機制，C6）
- scope=global 且無歧義 → 全域條目（T06 生成 dict_tags 投影，**NER 用
  BMESO 標注集 + N-gram key**——主上 2026-08-12 定案；見
  `flow-diagrams.md` 圖 2「T06 dict_tags 投影契約」）；
  scope=local → 僅列舉 occurrence 套用（Oracle #3：from-match 驗證防錯位）
  [REDESIGN（2026-08-13）：NER 全域修正改走 corrections `ner_dict_tags` → MTL
  ner task `dict_tags`（注入時機 = prepare-nlp 重跑，非 overlay）；POS 仍走
  scope global/local 套用。]
- **load_corrections 嚴格校驗（P1-5，REDESIGN 結構 B）**：對已存在檔一次驗證
  **`revision` / `refined` / `pos` / `ner_dict_tags`** 型別，任一不符立即
  `ValueError("invalid_corrections:<reason>")`，**不做 setdefault 寬容補值**
  （此檔是主上人工續修入口，隱性型別漂移會延遲到 overlay 才炸）。
  **結構 B 不含 `schema_version`**——v12 的 `schema_version / revision / refined /
  entries` 校驗語 `[DEPRECATED by REDESIGN（2026-08-13）]`（`entries` 已改
  `pos` + `ner_dict_tags`）。

### 6.4 消費鏈（translator 直接吃 + extractor 間接通道保留）

> **[DEPRECATED by REDESIGN（2026-08-13）]**：本圖 v12 語（NER 走 corrections
> overlay 進 translator）。REDESIGN 後：**NER 已由 dict_tags 落 sidecar**（不需
> overlay）；**POS 仍走 `apply_pos_ner_overlay`** 消費端純函數；新增
> **`nlp_digest` per-stance 失效重譯機制**（orchestrator:1452 skip 判定擴展，
> 重譯窗口 k..k+N，避免全書重翻）。完整現行鏈見 `flow-diagrams.md`「REDESIGN」
> 段。

```
prepare-nlp / review-nlp → corrections.json（修正 SSOT）
        ▼
translate：apply_pos_ner_overlay(sidecar, corrections, threshold=conf_upper)
        │   ← 消費端即時純函數（v12：不落盤、不寫 sidecar）
        ├─► translator prompt（$nlp_annotations 區塊，assemble/translator.py
        │     新參數；> 實作/測試屬 T09，08-12-translator-nlp-consume）
        └─► extractor：render_nlp_annotations 繼續吃重聚後 lexical_evidence
              （間接通道保留，雙通道皆吃新標注）
```

- **不變契約**：translator 對齊保證（等長數組 + 逐段兜底）不破；無 sidecar →
  nlp_annotations=None 原路退化（既有測試不破）；glossary 治理（§1-3）不變。

### 6.5 收斂準則

- 主上確認譯文正確 → 停；一輪 review-nlp 後 corrections revision 無變化 → 停；
  同 target+occurrence 連續 2 輪同建議仍不滿意 → 主上人工裁定。

### 6.6 與 §1.8 Evidence-Bound Lexical Claim 框架的關係

- 框架不變：NLP 標注（含 corrections 套用後）= 源文 lexical-evidence 投影；
  extractor/refiner 輸出 = 未授信 lexical claim；`GlossaryTerm` = 唯一核准映射。
- **v12 新增一層**：corrections 修正的是「證據本身」（標注），不是「譯法」；
  corrections 條目不經過 `validate_term_claim`（那是 glossary 入庫 gate，
  與 corrections 無關）。兩條 SSOT 通道互不干涉。

### 6.7 DEPRECATED — v9 correction ledger 契約（2026-08-12）

> **Deprecated by v12（主上定案 A + Oracle P0）**。保留決策軌跡，不刪。
> v12 與 v9 的差異：pos.json/ner.json 雙檔 → corrections.json 單檔；
> sidecar 從「可被 overlay 覆寫」→ 只讀 raw；overlay 從「落盤重建」→
> 消費端即時純函數。**任何「拆回雙檔 / overlay 覆寫 sidecar」的設計都是
> v9 復辟，不得重引入。**

> **[DEPRECATED by v12 + A2（2026-08-16）]**：v9 雙檔（pos.json/ner.json）
> 已由 corrections.json 單檔取代（v12），A2 再疊加人工修正通道（§6.8）——
> 本節只描述 v9 歷史契約，非現行。

- v9 位置：`state/<book>/nlp/pos.json` + `ner.json`（每書一本，沿 glossary.db
  per-book 模式）。
- v9 結構：`{schema_version:1, revision:N, entries:[{target, pos|ner, from,
  occurrences[{chapter,segment,token}], scope(global|local), confidence, comment,
  source, updated_at}]}`（完整契約見 `flow-diagrams.md` v9 圖 2，DEPRECATED）。
- v9 sidecar 語意：`nlp/ch{N}.nlp.json`（V1，[定]）寫入者限兩類——HanLP
  runner（raw baseline）與 overlay（覆寫為修正後產物）；confidence/provenance
  永不寫 sidecar（Oracle #1：V1 schema 不遷移）。
- v9 消費鏈：`prepare-nlp / review-nlp → ledger 修正 → overlay 重建 sidecar`
  → translate 吃新標注。
- **v9 被推翻根因（Oracle P0）**：overlay 覆寫唯一 raw baseline → 無法由
  ledger 確定性重建 sidecar；from-match 失效。v12 改 sidecar 只讀 + overlay
  即時純函數解此。

### 6.8 A2 人工修正通道（2026-08-16 主上裁示）：fix-nlp 重造 + reviewed A 案 + lexicon 四組

> **A2 為現行契約（SSOT = `08-16-ja-ner-a2-apply-nlp/prd.md` + design.md +
> `HANDOFF_0816_1241.md`）**。完整 CLI 語法、apply-nlp 渲染規則、否決軌跡、
> 實錘見 `flow-diagrams.md`「JA NER 修正架構 A2」段；本節聚焦 glossary /
> extractor 消費鏈的 A2 影響（§6.4 的 v12 圖語於 extractor 通道部分
> `[DEPRECATED by A2]`）。

- **fix-nlp CLI 三通道語法重造**：``--idx <章>/<段>/<token>``（0 起）取代
  ``--chapter/--stance/--term/--token-index``；ner 通道
  ``--to <surface> --tag <label>``（``--to`` = 期望實體 surface grep 錨、
  ``--tag`` 自由 label）；tok/pos 通道（zh/en 保留；**ja 移除**，A2-4 分流報
  「已移除」）。舊 ``--type`` IOBES 參數語意（`[BMESI]-TYPE` 含 I）已被
  ``--tag`` 自由 label 取代（``_BMESO_TAG_RE`` 放寬 `[A-Za-z0-9_:]+`）。
- **manual ner 條目 shape 擴充（reviewed SSOT = manual dict occurrences，
  主上裁示 A）**：``{"tokens": [...], "tags": [...], "surface": "羽根田",
  "label": "PERSON:FEMALE", "occurrences": [{"chapter": 4, "segment": 199,
  "occurrence": 1}, ...]}``——``surface`` = ``--to`` 值（apply-nlp source
  replace 的錨）、``label`` = 完整自由 label（``--tag`` 值）、``occurrences`` =
  **全書錯切出現清單**（主上裁示 B，非只錨點）。fix-nlp 寫入 = 已 review；
  **nlp.json 形狀不改**（真書實錘 ner 條目 100% list 形狀，全書 1533 條），
  consumer 讀取時比對（``reviewed_surfaces`` / ``split_lexical_evidence``，
  ledger.py），不寫回 nlp.json。
- **apply-nlp 渲染重疊規則（D5，2026-08-17 強化）**：同段多 NER 重疊經
  ``refine._resolve_ner_overlaps`` 解析——**包含關係→長 surface 勝**（prefix/
  suffix/中段子串，不限同起點）；**交叉/等長重疊→``ValueError`` 報錯**（NER
  語意衝突，交人工 ``fix-nlp`` 消歧）；CLI 捕獲→``Exit(2)``。完整契約、實例、
  測試點見 ``flow-diagrams.md``「JA NER 修正架構 A2」apply-nlp 段（D5 列）。
- **lexicon 拆分（extractor 只吃 reviewed）**：``lexical_evidence`` →
  ``entities_reviewed/entities_noreview/nouns_reviewed/nouns_noreview`` 四組
  （``split_lexical_evidence``）——``render_nlp_annotations``（extractor.py:34-66）
  **只吃 ``*_reviewed``**；``*_noreview`` 退待辦（``lexicon --side new`` +
  ``ner_candidates.csv`` 顯示；2026-08-17 取代 ``fix-nlp --list-new``）。舊兩組
  形狀（``entities`` / ``nouns``）向後相容照舊渲染。
- **與 §1.8 Evidence-Bound Lexical Claim 框架的關係**：不變——NLP 標注
  （含 A2 修正後）= 源文 lexical-evidence 投影；extractor 只消費
  ``*_reviewed``（主上已核准的 surface）進 prompt，``*_noreview`` 是
  **未授信 lexical-evidence**（待主上 review 校正），不注入——與「claim 未
  授信不得入 SSOT」精神一致。
- **與 glossary.db 的關係**：零耦合（不變）——manual dict / corrections /
  source_annotated 均不觸 glossary store；glossary 仍只由 extractor/refine/
  resolve/seed 寫入。
- **代價（主上接受）**：fix-nlp 尚未修正的 entities/nouns 不注入 extractor
  prompt（淨短）；``prepare-nlp --apply`` 重標不丟失（manual dict 不變 →
  reviewed 判定結果一致）。
- **已知限制（2026-08-16 主上裁示：不修，focus JA 翻譯）**：① zh/en tok/pos
  修正不被 ``prepare-nlp --apply`` 套用（``--apply`` 只讀 ``manual["ner"]``
  surface；tok/pos 修正寫 ``manual["tok"]``/``["pos"]`` 後不重標 = 死資料，
  ora-1 P0）；② manual NER entry 的 ``label``/BMESO ``tags`` 未驗證（畸形
  markup 可手改持久化，ora-1 P1a）。詳見 flow-diagrams.md「JA NER 修正架構
  A2」段兩條「已知限制」記錄。**不宣稱 zh/en 分流已滿足、不宣稱 manual
  label/tags 已驗證**。
- **出處誠實標記**：本 session 主上「不修」裁示為對話記錄（summary 形式），
  **原話未收錄 HANDOFF/master-quotes**（trellis mem 尚無法索引 OpenCode
  session log，provider adapter pending）——不得偽造 verbatim；裁示內容以
  flow-diagrams.md + task 三檔轉述為準。主上本次「高熵寫作契約」原話
  （verbatim）見 master-quotes.md §15。

---

## Common Mistakes

- **繞過 `validate_term_input` 直接 `upsert_term` 模型輸出**：所有 writer 必須先驗證。glossary 是 SSOT，不可讓 metadata 成為無界模型垃圾桶（oracle §2 row 6）。
- **把 extractor alias 規則「簡化」回字面 source-only 匹配**：會殺掉敬稱 alias（堀北さん），見 §1.7。
- **重新引入 `SourceAnalysisRecord` 正式 record class / 統一 evidence renderer / 五合一 `load_source_evidence`**：已駁回（見 §3）——那層抽象是「過度設計」被否決，但 **sidecar 校驗契約本身已落地 [定]，不得移除或簡化**：
  - **sidecar 契約 [定] = `source_digest` + `analyzer_id` 兩欄位 + 校驗 SSOT**：`nlp_chapter_is_valid`（runstore.py:311-348）只查 `source_digest` / `analyzer_id` 兩項（runstore.py:344-347），任一不符視為缺失重跑。這是「校驗」與「過度設計」的界線——簡化校驗 = 回歸 oracle 駁回前的無防禦狀態。
  - **T05（2026-08-13，已落地 [定]）**：`schema_version` 與 `source_lang` 已依主上裁示移除（主上原話「不要 json schema version」；零讀者欄位）——**勿重新引入**；`source_digest` / `analyzer_id` 兩項與校驗 SSOT 不得移除。
  - **index 同構契約 [定]**：sidecar `segments[].index` 值 == chapter JSON `segments[].index` 值（runner.py:362 全量遍歷含空段）；消費端以 **index 值**配對、**禁用數組位置**（過濾空段後位置偏移）。完整契約見 `flow-diagrams.md`「T05 index 同構契約」。
  - **勿混淆（schema_version 已全線移除）**：`corrections.json`（ledger）**結構 B
    不含 `schema_version`**（REDESIGN 2026-08-13，主上裁示 B；v12 舊主張
    「ledger `schema_version` 不動、§6.3 仍查」`[DEPRECATED by REDESIGN（2026-08-13）]`
    = historical v12）——現行校驗 = `revision / refined / pos / ner_dict_tags` 四項
    型別（`_validate_corrections`，ledger.py:146-195，`_CORRECTIONS_KEYS` 定死
    此四 key）；**無 `schema_version` 欄位、無讀者查它**。勿因 sidecar 曾移除
    schema_version 而誤以為 corrections 仍有此欄；也勿反過來「為保險加回」——
    `_CORRECTIONS_KEYS` 會拒絕多餘 key。
- **假設 `validate_term_input` 驗證 target 出現性**：`target_text` 參數目前未使用；target 出現性由 extractor.py:151-154 的 deterministic gate 負責。
- **把 extractor 的 invalid term 當成 abort**：extractor 呼叫點是 `continue` 跳過（自動化批次不中斷）；refiner 呼叫點才讓 `ValueError` 上拋（互動命令明確失敗）。
- **動 prompts.py:165/:430 的 `$candidates_json`**：那是 glossary_history 模板，與已刪除的 `RefineSuggestion.candidates` 無關。
- **宣稱 occurrence gate 是 mapping validation**：它只驗證出現性，不驗證映射正確性（oracle §2 row 7）。
- **v12：corrections 觸 glossary store**：corrections 是獨立 SSOT（§6），與
  glossary.db 零耦合；任何「corrections 修正同步進 glossary.db」的設計都是
  v3 錨點同步的復辟（已作廢）。
- **v12：直接改 sidecar / 把 confidence 寫進 sidecar / overlay 覆寫 sidecar**：
  sidecar = 只讀 raw baseline，寫入者**僅 HanLP runner**；confidence/provenance
  留 corrections（V1 schema 不遷移，Oracle #1）；overlay 是消費端即時純函數
  不落盤。任何「overlay 覆寫 sidecar」路徑都是 v9 復辟（§6.7）。
- **v12：把 corrections 條目送去 `validate_term_claim`**：那是 glossary 入庫
  gate，與 corrections 無關（§6.6）；corrections 修的是標注，不是譯法。
- **v12：NER from:null / BIO 標籤**：NER 修正只能改既有 span 型別，from 必填
  （from:null 由 `RefineOutputError` 拒絕）；label space = msra span 標籤
  （PERSON/LOCATION/ORGANIZATION/...），**不得用 B-ORG/I-ORG BIO 標籤**（P1-1）。
  **[DEPRECATED by REDESIGN（2026-08-13）]**：NER 修正通道已改走 HanLP
  `dict_tags`（`ner_dict_tags`，無 kind/from，N-gram tuple key + BMESO tuple
  value），不再經 corrections entries overlay；見 §6.2 結構 B 與
  `flow-diagrams.md`「REDESIGN」段。
- **REDESIGN：重新引入 corrections `kind` / NER 走 overlay**：REDESIGN 定稿
  （2026-08-13）結構 B 以頂層 `pos` + `ner_dict_tags` 取代 `kind`；NER 走
  dict_tags 直接落 sidecar，**不需 overlay**。任何「拆回 kind / NER overlay」
  設計都是 v12 語復辟（§6.2/§6.4 DEPRECATED 標記）。
- **REDESIGN：全書重翻**：`nlp_digest` 只重譯失效窗口 k..k+N（自己 + 後 N
  句），其餘原樣；**不得因單一標注變更觸發全書重譯**（主上核心約束）。
- **A2：把 noreview entities/nouns 注入 extractor prompt**：`render_nlp_annotations`
  只吃 `*_reviewed`；`*_noreview` 是未授信 lexical-evidence（待主上 review
  校正），退待辦（`lexicon --side new` / `ner_candidates.csv`），**不注入**。
- **A2：把 reviewed flag 寫回 nlp.json**：reviewed SSOT = manual dict
  occurrences（主上裁示 A）——nlp.json 形狀不改（raw MTL list，真書實錘 1533
  條），consumer 讀取時比對（`split_lexical_evidence` / `lexicon --side new`），
  **不寫回 nlp.json**（寫回會被 `prepare-nlp --apply` 重跑覆寫沖掉）。
- **A2：重造後仍用舊 fix-nlp 語法（`--chapter/--stance/--term/--type/
  --token-index`）**：A2 已改 `--idx <章>/<段>/<token>` + `--to/--tag`；
  待辦檢視用 `lexicon --side new`（2026-08-17 取代 `--list-new`）；
  ja tok/pos 通道已移除（A2-4）。
- **吃 book 參數的命令契約 = 源檔路徑（2026-08-18 對齊）**：lexicon 初版
  實作吃 `state/<目錄名>` 直查，主上傳 epub 檔名（glob 展開）→ 誤報「尚無
  進度」（2026-08-17 實錘）。**全 repo 統一源檔路徑契約**（主上 2026-08-18
  指令：工作流必然用 epub 檔名跑，同樣工作流）——lexicon/fix-nlp/apply-nlp
  三命令 book 參數一律走 `_runstore_for`（cli.py:231-240）：`_require_input_file`
  驗證檔案存在（不存在 → Exit 1「输入文件不存在」），epub → `slugify(title)`
   目錄，與 prepare-nlp/nlp-util 一致；`""`/`.`/`..` 非檔案 → 同樣「输入文件
  不存在」Exit 1（路徑逃逸自然被拒）。**新命令一律沿用此契約**。

---

## 7. prepare 逐章證據管線 + glossary provenance（2026-08-21，分層歸併管線）

> **2026-08-21 更新（08-21-llm-evidence-merge）**：本節管線已由「並行 map +
> 純 Python first-wins 覆寫 analysis.json」改為「**循序 map + 逐章暫存 +
> digest 驅動終局逐角色 LLM 歸併**」。舊 08-20 純 Python 覆寫是缺陷（逐章
> cheap 證據把 strong 抽樣 rich 聖經覆寫成「不明」，範例書 6 角色 4 個
> sexual_excitation_cues=「不明」），已廢棄。本節現行契約 = 新管線。
> PROVISIONAL/FINAL/manual provenance 語意（§7.3 起）不變。

### 7.1 Scope / Trigger

- **問題**：舊 `prepare` 只用 3 點抽樣（首/中/尾章各 2800 chars）做全書
  style/角色/術語分析；且逐章 cheap 證據 first-wins 覆寫 `analysis.json`
  rich 聖經（rich 欄位被「不明」污染）。
- **目標模型**：分層歸併管線——
  1. **抽樣熱身**（Phase 1，不變）：3 點抽樣 → `Analyzer.analyze`（strong tier）
     → `seed_glossary(final=False)` 寫 **PROVISIONAL** 佔位 + `analysis.json`
     draft（rich 聖經 seed）。**抽樣輸出是 rich 聖經 seed，不是最終 scope**。
  2. **逐章 map**（Phase 2，`_map_chapter_evidence`）：**循序**（無並行）；
     每章產出 digest（fast tier）+ scope（cheap tier，`Analyzer.analyze_chapter`
     吃 **book_brief + 累積 merged {character/term}**，全回饋）；每章完 cheap
     累積併入 `character.json`/`term.json` 暫存（零 LLM）。見 §7.8.4 新契約。
  3. **終局歸併**（Phase 3，`_finalize_bible`）：**digest 驅動**——證據不變 →
     不重 merge、不 save（analysis.json 逐位元不變）；變 → **只重 merge 受影響
     角色**（逐角色 strong LLM 高熵歸併，岔路1B）+ terms 純 Python reduce +
     `seed_glossary(final=True)` 重 seed glossary（FINAL 覆寫 PROVISIONAL，
     不覆寫 manual/approved）。

### 7.2 Signatures

```python
# trans_novel/agents/analyzer.py
def normalize_chapter_evidence(source_text: str, raw: Any) -> dict[str, Any]
    """逐章证据准入闸（纯函数，零 LLM）。丢弃捏造 source / 控制字符 /
    超长 / 非 schema 字段；绝不崩溃、绝不静默截断、绝不写入无效数据。
    仅保留 characters/terms/style_note 三个 schema 字段。"""

def drop_unknown(value: Any) -> Any
    """递归丢「不明」/空值（预滤波，纯函数）。字符串「不明」/空白→None；
    巢状 dict/list 递归过滤，空结果→None；标量原样保留。"""

def _prefer_known(base: Any, override: Any) -> Any
    """merge 语义（递归）：override 有值（非「不明」/非空）取 override，
    否则取 base（若有值）。保证「『不明』視為 absence，優先保留抽樣/任一
    章有值者」。"""

def analyze_chapter(self, source_text: str, book_brief: str,
                    known_context: str = "") -> dict[str, Any]
    """逐章分析（cheap tier）。known_context = 前序章节累积 merged
    {character/term}（纯 Python derive，丢「不明」/空值，全回馈 Q1=A）。
    失败回退 {}（_ask_json default={}）。"""

def merge_character_bible(self, source: str, sampling_entry: dict,
                          chapter_evidence: list[dict], book_brief: str = "") -> dict
    """逐角色 strong LLM 高熵归并。无章节证据→直接返回抽样 entry（零 LLM）；
    LLM 失败/非对象/无效→回退抽样 entry（不中断管线）；source 身份绑定；
    输出经 _prefer_known 融合（LLM「不明」不覆写有值者）。"""

def seed_glossary(self, store, analysis, *, final: bool = False) -> int
    """final=False（抽样热热身）→ status='provisional', first_chapter=0。
    final=True（书级汇总）→ 逐条读 entry 自带 first_chapter，经
    upsert_term(replace_provisional=True) 覆写 PROVISIONAL 占位。"""

def rich_bible_brief(self, analysis: dict[str, Any]) -> str
    """把 merged rich 角色圣经渲染成给译者的 side-info（age/sexual cues/
    illustrate_reference/note），注入翻译 prompt。"""

# trans_novel/glossary/store.py
def upsert_term(self, term, chapter=None, *, replace_provisional=False) -> str
    """返回 'inserted'|'unchanged'|'conflict'|'replaced'。
    replace_provisional=True：仅当既有条目 status='provisional' 才全量覆写
    target/reading/gender/aliases/first_chapter/note 并转 status='ok'；
    对 status=ok/conflict 的 manual/approved 条目绝不覆写 target——不同则记冲突。"""

# trans_novel/pipeline/runstore.py
def character_path(self) -> str / def term_path(self) -> str
def save_character_evidence(self, ci: int, chars: list) -> None
def load_character_evidence(self) -> dict   # {"<ch_idx>": [ {逐章角色证据} ]}
def save_term_evidence(self, ci: int, terms: list) -> None
def load_term_evidence(self) -> dict        # 同上，存术语；全走 write_json_atomic

# trans_novel/pipeline/orchestrator.py
def _map_chapter_evidence(self, loaded, chapters, store, progress=None)
    """循序 map（无并行）。每章输入 = book_brief + _render_accumulated(store)；
    每章完 save_character_evidence/save_term_evidence（零 LLM 累积）。"""
def _render_accumulated(self, store: RunStore) -> str
    """把累积 merged {character/term} 渲染成逐章分析师回馈情境文本（纯 Python）。"""
def _accumulate_evidence(character_data: dict, term_data: dict) -> tuple[list, list]
    """纯 Python derive 累积 merged（零 LLM）。identity first-wins；
    rich 字段收集非「不明」/非空值（drop_unknown）。"""
def _migrate_staging_if_needed(store) -> None
    """老书迁移：逐章 meta["chapter_analysis"] backfill 到 character.json/term.json。"""
def _evidence_digest(entries: list) -> str
def _finalize_bible(self, store, analysis, loaded, chapters, book_brief) -> None
    """终局归并（digest 驱动，逐角色 LLM merge + terms 纯 Python reduce）。"""
def _reduce_terms(sampling_terms: dict, term_evidence: dict) -> tuple[list, str]
def _collect_style_notes(loaded, chapters) -> list[str]
```

### 7.3 Contracts（資料模型）

- **digest 存 `meta["source_digest"]`**（既有穩定欄位，**不動**——主上裁示 B）。
- **逐章分析存 `meta["chapter_analysis"]`**（冪等標記）：
  ```json
  {
    "characters": [{"source","target","reading","gender","note"}],
    "terms": [{"source","target","reading","type","note"}],
    "style_note": ""
  }
  ```
- **逐章暫存（新，`state/<book>/` 與 analysis.json 同目錄）**：
  - `character.json` = `{"<ch_idx>": [ {逐章角色證據（全 rich 欄位）} ]}`
  - `term.json` = `{"<ch_idx>": [ {逐章術語證據} ]}`
  - 只當暫存：逐章 map 累積層（零 LLM）；終局歸併讀它。原子寫。
- **書級 scope 存 `analysis.json`**：
  - `characters` = merged rich 聖經（逐角色 LLM 歸併產出）
  - `terms` / `style_notes` = 純 Python reduce 產出
  - `characters_digest` = `{"<source>": hash}`（逐 source；hash = 抽樣 entry +
    該角色全部章證據）
  - `terms_digest` = 全體 hash
  - `sampling_characters` / `sampling_terms` = **抽樣 seed 另存**（merge 後
    `analysis["characters"]` 被覆寫為 merged bible，seed 需另存供 digest 穩定）
  - **不拆 schema version**（主上明令；加欄位可）。
- **glossary.db `status`**：`provisional`（抽樣熱身佔位）/ `ok`（FINAL 或
  manual/approved）/ `conflict`（target 分歧）。
- **消費語意（orphan provisional 不注入）**：翻譯消費端 `terms_in` /
  `terms_in_text` 跳過 `status='provisional'` 草稿，僅注入 `ok` / `conflict`；
  `all_terms()` / `glossary list` 仍回傳全部（供人工檢視）。
- **冪等**：`_map_chapter_evidence` 對已有 `chapter_analysis` 的章跳過
  （不重複消費 LLM）；`_finalize_bible` 證據不變（digest 命中）→ 不重 merge、
  不 save。

### 7.4 Validation & Error Matrix

| 條件 | 行為 |
|---|---|
| `analyze_chapter` LLM 失敗 | 回退 `{}`，不中斷管線（Agent 契約） |
| `normalize_chapter_evidence` 遇非 dict | 回 `{}` |
| source 未出現於章源文（捏造實體） | 該 claim 丟棄（不寫入） |
| 任一字符串欄位含控制字符（Cc） | 該 claim 丟棄 |
| source/target 長度 >64 | 該 claim 丟棄 |
| 非 schema 欄位 | 丟棄 |
| `drop_unknown` 遇「不明」/空白/空巢狀 | 回 `None`（absence，不是值） |
| `merge_character_bible` 無章證據 | 直接回抽樣 entry（零 LLM） |
| `merge_character_bible` LLM 失敗/非 dict/無效 | 回退抽樣 entry，不 abort |
| `merge_character_bible` LLM 輸出 rich 欄位=「不明」 | `_prefer_known` 保留抽樣/章證據有值者 |
| 證據不變（characters_digest 全命中且 source 集合一致） | 不重 merge、不 save、逐位元不變（`bible_merge_skipped`） |
| 證據變 | 只重 merge 受影響角色；其餘保留既有 merged entry |
| 既有條目 status=provisional + replace_provisional | 全量覆寫，status→ok，回 'replaced' |
| 既有條目 status=ok/conflict + replace_provisional，target 不同 | 記衝突，status→conflict，回 'conflict' |
| 既有條目 status=ok/conflict + replace_provisional，target 相同 | 不併 metadata，回 'unchanged'（sacrosanct） |

### 7.5 Good / Base / Bad Cases

- **Good**：strong 抽樣聖經 age/sexual cues 有值 → 逐章 cheap 證據該欄「不明」
  → 終局 merge 後 rich 欄位保留抽樣有值者（不變「不明」）。
- **Good**：書級 final 覆寫抽樣 provisional——sample target「樣本譯名」→
  chapter target「章節譯名」，db 更新、status=ok。
- **Base**：既有 manual/approved 條目（status=ok）不被 final 覆寫；target 分歧
  記 conflict（sacrosanct，主上續修 100 > LLM 草稿 80）。
- **Bad**：模型捏造 source → `normalize_chapter_evidence` 丟棄，絕不進
  `chapter.meta` / 暫存 / glossary.db。

### 7.6 Tests Required（斷言點）

- `tests/test_evidence_merge.py`（17 測試，2026-08-21 新增）：
  - `drop_unknown`：不明/空/巢狀；純函數零 LLM。
  - RunStore 暫存 round-trip、原子性。
  - `_accumulate_evidence`：identity first-wins、rich 收集非「不明」值。
  - `merge_character_bible`：失敗回退抽樣 entry、source 身份綁定、
    `_prefer_known` 保留有值者。
  - digest 穩定重跑：證據不變 → 1 call、analysis.json 逐位元不變。
  - 證據變更 → 只重 merge 受影響角色。
  - 端到端 rich 注入翻譯 prompt。
- `normalize_chapter_evidence`：捏造 source / 控制字符 / 超長丟棄、合法保留。
- provenance：final 覆寫 provisional target；manual/approved 不覆寫（記 conflict）。
- 冪等續跑：已有 `chapter_analysis` 的章跳過，無重複 LLM 調用。
- 消費過濾：`terms_in`/`terms_in_text` 跳過 provisional 草稿；ok/conflict 注入。

### 7.7 Wrong vs Correct

#### Wrong（08-20 舊管線——本任務修的缺陷）
逐章 cheap 證據 first-wins 整包保留（`characters[source]=dict(item)`，只智慧
合併 note/gender），`_build_understanding` **無條件覆寫** `analysis["characters"]`
/`["terms"]` → strong 抽樣 rich 聖經被「不明」消滅（範例書 6 角色 4 個
sexual_excitation_cues=「不明」）。

#### Correct（08-21 新管線）
逐章證據只進 `character.json`/`term.json` 暫存；終局 digest 驅動**逐角色**
strong LLM 高熵歸併 → merged rich 聖經進 `analysis.json`；抽樣 seed 另存
`sampling_characters`/`sampling_terms`；「不明」視為 absence（`drop_unknown` +
`_prefer_known`）。

#### Wrong（digest 折進新 dict）
把 digest 折進 `meta["evidence"]["digest"]` dict 並對既有 `source_digest`
消費者做 migration——搬動既有穩定欄位，blast radius 大。

#### Correct
digest 留在既有 `meta["source_digest"]` 不動；書級歸併 digest 另存
`analysis["characters_digest"]`（逐 source）/`terms_digest`。既有消費者不需改動。

### 7.8 主上自調 ANALYZER 欄位不可刪（2026-08-20 教訓，最高優先）

### 7.8 主上自調 ANALYZER 欄位不可刪（2026-08-20 教訓，最高優先）

> **教訓**：ora-1 曾把 `ANALYZER_SYSTEM` 的 `human` / `age` / `sexual_excitation_cues` /
> `sexual_inhibition_cues` / `sexual_desire_and_arousal` / `illustrate_reference`
> 當「無關 fields / scope creep」叫 tre-4 刪除。這些是**主上花很多時間自調的
> Sexual Script Theory + 給插畫師的欄位**，不是 scope creep。刪除造成主上大怒、
> 需從 opencode.db session transcript 撈回。**教訓：主上自調的 prompt 欄位是最高
> 優先，oracle/agent 一律不得擅自刪，除非主上明示「刪」。**

#### 7.8.1 Contract：共享 fragment 一字不丟

- `_ANALYZER_ENTITY_FIELDS`（prompts.py）是**書級 + 逐章 ANALYZER 共用的 characters
  schema 單一來源**。改它 → 兩者同時變。
- 完整欄位（一字不丟，勿再刪減）：
  `source` / `target` / `reading` / `gender` / `note` / `human` / `age` /
  `sexual_excitation_cues` / `sexual_inhibition_cues` /
  `sexual_desire_and_arousal`（巢狀 6 欄）/ `illustrate_reference`（巢狀給插畫師）.
- 逐章 `ANALYZER_CHAPTER_SYSTEM` 與書級 `ANALYZER_SYSTEM` 都注入同一 fragment，
  因此**每一章的角色分析也產出這些欄位**（主上的意圖）。

#### 7.8.2 Contract：admission gate 保留巢狀欄位

- `_CHARACTER_FIELDS`（analyzer.py）必須涵蓋上述全部欄位（含巢狀 dict），否則
  `normalize_chapter_evidence` 會把主上欄位當「非 schema」丟掉。
- `_clean_field`：巢狀 dict/list **保留原樣**（遞迴清洗），非標量標量回空串。
- `_valid_claim`：巢狀 dict/list 只遞迴查**控制字符**，**不設長度上限**（那是
  給插畫師的自由文本，非 SSOT 身份欄位）；僅 `source`/`target` 等身份欄位做
  >64 長度檢查。

#### 7.8.3 Wrong vs Correct

#### Wrong
oracle 說「這些欄位無 consumer、是 scope creep」→ tre-4 刪除 prompt 欄位 →
主上精心調的 Sexual Script Theory / 插畫分析消失。

#### Correct
主上自調欄位**永不擅自刪**；保留於共享 fragment、admission gate 一併保留。
要改 prompt 欄位 → 先問主上；主上明確說「刪」才刪。

---

## 8. glossary provenance 列（7-section 模板）

> 2026-08-22 架構審查 #2：`glossary` 表新增 `provenance` 列，區分自動/人工來源，
> 使 purge 第 4 層能精確清理 LLM 自動寫入的污染，同時保護人工條目。

### 8.1 Scope / Trigger

- **範圍**：glossary.db 表結構 + `GlossaryTerm` dataclass + 所有寫入點（`seed_glossary`/`extractor`）+ purge 第 4 層。
- **觸發**：`GlossaryStore.__init__` 開啟時自動遷移（`_add_column_if_missing`）。
- **背景**：舊 `status` 列（ok/provisional）無法區分「自動 ok」與「人工 ok」；purge 僅能刪 provisional，無法清理 LLM 自動寫入的 ok 污染。新增 `provenance` 列解決此區分。

### 8.2 Signatures

```python
# glossary/store.py:40-65
@dataclass
class GlossaryTerm:
    ...
    provenance: str = "unknown"  # auto | human | unknown

# glossary/store.py:68-81
_CREATE_GLOSSARY_TABLE = """
CREATE TABLE IF NOT EXISTS glossary (
    ...
    provenance    TEXT DEFAULT 'unknown',
    updated_at    REAL
)
"""

# glossary/store.py:230-237
class GlossaryStore:
    def __init__(self, db_path: str):
        ...
        self._add_column_if_missing()

    def _add_column_if_missing(self) -> None:
        """在旧 glossary.db 上补充缺失列（向后兼容）。"""
        self._add_col_if_missing("provenance", "TEXT DEFAULT 'unknown'")
        ...

    def _add_col_if_missing(self, col: str, definition: str) -> None:
        try:
            self.conn.execute(f"ALTER TABLE glossary ADD COLUMN {col} {definition}")
        except sqlite3.OperationalError:
            pass
```

### 8.3 Contracts

- **值定義**：
  - `auto` — LLM 管線寫入（`seed_glossary` final 或 provisional、`GlossaryExtractor`）
  - `human` — 人工建立/確認
  - `unknown` — 既有遺留行（列缺省值）；**安全預設：不被 purge 自動刪除**

- **寫入點**：
  - `seed_glossary`：`GlossaryTerm(..., provenance="auto")`（final 與 provisional 皆 auto）
  - `extractor.extract`：`GlossaryTerm(..., provenance="auto")`
  - 人工 upsert：`provenance="human"`（或省略，用 `"unknown"` 缺省）

- **purge 第 4 層**：
  ```python
  for term in glossary.all_terms():
      if term.provenance != "auto":
          continue
      if not _term_kept(term.source, narrative_text, narrative_term_srcs):
          glossary_delete.append(term.source)
  ```
  - **僅** `provenance='auto'` 且 `_term_kept` 為 False 的條目被刪除。
  - `unknown`/`human` 不動。
  - **舊寫法** `term.status != "provisional"` 已替換為 `term.provenance != "auto"`。

### 8.4 Validation & Error Matrix

| 條件 | 行為 |
|------|------|
| 舊 glossary.db 無 `provenance` 列 | `ALTER TABLE ADD COLUMN` 不報錯，既有行 `provenance='unknown'` |
| `seed_glossary(final=True)` | 寫 `provenance="auto"`，`status="ok"` |
| `seed_glossary(final=False)` | 寫 `provenance="auto"`，`status="provisional"` |
| `extractor` 寫入 | `provenance="auto"` |
| purge 遇 `provenance="human"` | 保留，不刪除 |
| purge 遇 `provenance="unknown"` | 保留，不刪除（安全預設） |
| purge 遇 `provenance="auto"` 且 source 不在叙事 | 刪除 |

### 8.5 Good / Base / Bad Cases

**Good case（自動條目被 purge 清理）**：
```python
store.upsert_term(GlossaryTerm(source="フランス書院", target="フランス書院", provenance="auto"))
# purge 時：provenance=auto 且 source 不在叙事 → 刪除
```

**Base case（人工條目被保護）**：
```python
store.upsert_term(GlossaryTerm(source="全裸", target="全裸", provenance="human"))
# purge 時：provenance=human → 保留
```

**Bad case（舊寫法誤刪人工 ok）**：
```python
# 舊：if term.status != "provisional": continue
# 問題：人工 ok 條目（status=ok）也被 purge 清理
# 新：if term.provenance != "auto": continue
# 修復：只有 LLM 自動條目被清理
```

### 8.6 Tests Required

- `tests/test_glossary_agents.py::TestGlossaryProvenance::test_seed_glossary_writes_auto_provenance` — `seed_glossary` 寫 `provenance='auto'`
- `tests/test_glossary_agents.py::TestGlossaryProvenance::test_extractor_writes_auto_provenance` — extractor 寫 `provenance='auto'`
- `tests/test_glossary_agents.py::TestGlossaryProvenance::test_provenance_human_not_purged` — human/unknown 不被 purge 删
- `tests/test_glossary_agents.py::TestGlossaryProvenance::test_old_db_without_provenance_opens` — 舊 DB ALTER 不報錯

### 8.7 Wrong vs Correct

#### Wrong
```python
# 舊寫法：用 status 判斷是否自動
if term.status != "provisional":
    continue  # 跳過 ok 條目 → 但人工 ok 也被跳過
```

#### Correct
```python
# 新寫法：用 provenance 判斷
if term.provenance != "auto":
    continue  # 只清理 auto 條目
```

---

## 9. purge 形狀保全 Gotcha

> 2026-08-22 架構審查 #1：`analysis.json` 的 `sampling_terms`/`sampling_characters` 為
> **dict**（key=source, value=元資料 dict），`terms` 為 **list**（dict 元素）。
> purge 第 3 層必須保持各自形狀，不得將 dict 重寫成 `list[str]`。

### 9.1 Wrong vs Correct

#### Wrong
```python
# 對所有桶套用 list-comprehension
for bucket in ("terms", "sampling_terms"):
    analysis[bucket] = [t for t in analysis[bucket] if _keep(t)]
# 問題：對 dict 桶迭代得到 key 字串，不會比對到 source、又會把 dict 重寫成 list[str]
```

#### Correct
```python
# 按桶形狀分流
_LIST_BUCKETS = ("terms",)
_DICT_BUCKETS = ("sampling_terms", "sampling_characters")
for bucket in _LIST_BUCKETS:
    for t in analysis.get(bucket, []) or []:
        src = t.get("source") if isinstance(t, dict) else None
        ...
for bucket in _DICT_BUCKETS:
    for src, _val in (analysis.get(bucket) or {}).items():
        ...
```

### 9.2 Tests Required

- `tests/test_style_vote.py::TestMetaPurge::test_purge_preserves_dict_shape` — `sampling_terms`/`sampling_characters` purge 後仍為 dict、value 元資料完整。

### 9.3 Common Mistake

> **Don't**: 對 `sampling_terms`/`sampling_characters` 套用 `for t in analysis[bucket]` 迭代——對 dict 迭代得到 key 字串，`t.get("source")` 永遠 `None`。
>
> **Instead**: 用 `.items()` 迭代 dict 桶，key 即 source 字串，value 為元資料 dict。

---
## 10. 術語表注入側裁剪契約（2026-08-25）

> 背景：glossary.db 隨逐章抽取線性增長（實測一本書 1806 條，全量渲染
> ≈108,696 字元 ≈54k token）。任何把 `all_terms()` 全量渲染進 LLM prompt 的
> 路徑都是成本炸彈——實測全書審校單一 chunk 請求中術語表佔 user prompt 75%。

### 10.1 契約

- **注入側必須按請求範圍裁剪**：用 `GlossaryStore.terms_in(terms, text)`
  只送「source/別名在本次餵給模型的源文中出現」的條目。
  - translator：批級（`_filter_batch_terms`，translator.py:104-105）
  - reviewer：chunk 級（`review_chapter` 內 `terms_in(章級候選池, 塊源文)`，2026-10-25
    `review-budget-glossary-bloat` 起生效；此前一度退化成章級整池注入並撞總帳）
  - polisher：子批級（`Polisher.rewrite` 內 `terms_in`，2026-10-25 起；此前是章級整池）
  - 上述三者的共同口徑：`chapter_term_snapshot` / 章級 `terms_in` **只是候選池**，
    真正注入的永遠是請求範圍內的命中子集；且注入前必須通過
    `input_budget_for(ledger, CLAMP_FLOOR)` 的渲染後预算檢查（超則折半，單筆仍超則 fail-loud）。
  - GlossaryExtractor：批級（`extract_and_store` 內，extractor.py:299）
- **新增消費全量術語表的路徑前，先問：這個 LLM 呼叫真的需要全書視野嗎？**
  取證索引（BookEvidenceIndex）需要全量；prompt 注入幾乎從不需要。
- **`terms_in` 同時跳過 `status='provisional'`**；`ok`/`conflict` 照常注入。

### 10.2 status 生命週期

`status ∈ {'provisional', 'ok', 'conflict', 'retired'}`。`retired` =
glossary-review 審查判定的噪音條目（短語級/通用詞/重複/錯標），僅標記不物理
刪除；寫入者唯一 = CLI `glossary-review --apply`（`GlossaryStore.retire_term`）。
`all_terms()` 目前**仍返回 retired 條目**（供檢視/復原）；注入側靠 terms_in
的命中過濾自然稀釋。若未來要讓 all_terms 排除 retired，屬獨立契約變更，
需同步審視 recurrence matcher 與書級 reduce。

### 10.3 Tests Required

- `tests/test_orchestrator.py::test_review_filters_glossary_per_chunk`
- `tests/test_glossary_agents.py::TestExtractor::test_existing_context_filtered_by_batch_source`
- `tests/test_glossary_agents.py::TestGlossaryReviewer`（dry-run/apply/malformed/unknown-source）


### 10.4 術語合併（glossary-merge，2026-08-25）

- 兩階段：確定性預分組（NFKC casefold 子串包含 / 共享別名 / 相同 target，
  union-find，glossary/merge.py `pre_group_terms`）→ LLM 裁決 canonical/members
  （`GlossaryMerger`，refine persona）。
- **canonical 只能從既有 source 選**；LLM 不得造新 PK。校驗違反 → 整組丟棄
  記錄，不落庫。
- `--apply`：`merge_absorb` 吸收成員獨有 aliases/reading/note；target 不同走
  term_conflicts 不覆寫；members `status='retired'` + note `merged→<canonical>`；
  `alias == canonical_source` 不進 `aliases`（self-alias 排除，2026-09-19）。
- review v2 協議：noise 條目可附 `merge_into`（必須命中同批 source，否則丟棄
  記錄）與 `suggested_target`。

### 10.5 人工白名單 SSOT：glossary.keep 欄位（2026-08-25）

- `glossary.keep INTEGER DEFAULT 0`（遷移走 `_add_col_if_missing`）；1=審校時
  無條件判 keep，覆蓋模型判定並清除 merge_into/suggested_target。
- **寫入者唯一** = CLI `glossary-keep`（`set_keep`；`--remove` 清除）。
  `upsert_term` 各 UPDATE 分支不觸及此欄、INSERT 不含此欄（DEFAULT 0）——
  抽取/合併流程天然不會洗掉人工標記；新增寫入路徑時必須維持此性質。
- 報告 records 每條附 `"keep": bool`；summary 附 `whitelist_overridden`。

### 10.6 術語策展命令簽名契約（2026-08-25）

#### 1. Scope / Trigger

新增三條 CLI 命令（質量檢查 panel），全部遵循 book 參數契約
（`_runstore_for`；源檔路徑非資料夾）。

#### 2. Signatures

```
glossary-review INPUT [--apply] [--batch-size N]
glossary-merge  INPUT [--apply] [--batch-size N]
glossary-keep   INPUT SOURCES... [--remove]
glossary pick-names INPUT [--apply]
```

- `glossary-review`：LLM 逐條判定 keep/noise；dry-run 寫報告不改庫；
  `--apply` 對 noise 條目 `retire_term`。
- `glossary-merge`：確定性預分組（子串/共享別名/同 target，零 LLM）→ LLM
  裁決 canonical/members → dry-run 報告 / `--apply` 吸收+retired。
- `glossary-keep`：**純 DB 操作，不調 LLM**——白名單標記應在 review 之前跑。
- `glossary pick-names`（09-07-term-target-picker）：對既有 PERSON 條目重跑
  lookup→cache→pick→validate，不重譯，零 LLM；預設 dry-run 只出報告（glossary
  零寫入，cache 快照照常更新），唯一 option `--apply` 經 `validate_term_claim`
  收斂——ok 分歧記 conflict 不覆寫，manual 跳過，retired 排除；沿冪等語義。

#### 3. Contracts

- review 輸出協議每條：`{source, verdict:"keep|noise", reason,
  suggested_type?, merge_into?, suggested_target?}`；整響應含 `"complete": true`
  （**位置不拘**）。
- merge 輸出協議：`{merges:[{canonical, members, target, reading, aliases,
  note}], "complete":true}`；canonical/members 必須精確命中組內 source。
- 白名單 SSOT = `glossary.keep` 欄位（§10.5）；報告 records 附 `"keep": bool`，
  summary 附 `whitelist_overridden`。
- 報告落點：`<run_dir>/glossary_review/<ts>.json`、
  `<run_dir>/glossary_merge/<ts>.json`。

#### 4. Validation & Error Matrix

| 條件 | 行為 |
|---|---|
| 整響應級違反（缺 complete / 非對象 / 列表缺失） | raise 協議錯誤（`GlossaryReviewError` / `GlossaryMergeError`），DB 不變；其中 `malformed_json` / `completion_marker_missing` 爲可能瞬時的錯誤，`review_terms` 會對同批重試最多 3 次（見 08-26-glossary-reviewer-retry），仍失敗才 raise；`response_not_object` 確定性錯誤不重試 |
| 條目級畸形（非對象 / 未知 source / verdict 非法） | 丟棄 + 記 `dropped_unknown`，其餘照常 |
| merge_into 指向批外 / 自身 / 自身也判 noise 的條目 | 欄位丟棄 + 記錄 |
| merge 組 canonical∉組 / members 重複遺漏 | 整組丟棄 + 記錄，不落庫 |
| --keep/--unkeep source 不存在 | 提示「库里没有」，不中斷 |

#### 5. Good/Base/Bad Cases

- Good：`glossary-keep` 標記 → `glossary-review` dry-run 抽查報告 → `--apply`
  → `glossary-merge` dry-run → `--apply`。
- Base：直接 `glossary-review --apply`（無白名單，模型判定全權）。
- Bad：跳過 dry-run 直接 `--apply` 後依賴 merge_into 做人工裁決——
  merge_into 僅為建議信號，apply 不消費它。

#### 6. Tests Required

- `tests/test_glossary_agents.py::TestGlossaryReviewer`（dry-run 分批 /
  apply retired / 條目容錯 / merge_into 校驗 / 白名單覆蓋）
- `::TestGlossaryMerge`（預分組 / dry-run 庫不變 / apply 吸收+conflict /
  非法組丟棄）
- `::test_glossary_keep_command_marks_and_removes`（CliRunner 冒煙）

#### 7. Wrong vs Correct

#### Wrong
```bash
# 把白名單標記綁在燒 LLM 的審校命令上——只想標記也得付一次全書審校成本
glossary-review *All.epub --keep ハーレム乱交
```
#### Correct
```bash
# 純 DB 標記先行（零 LLM），審校自動生效
glossary-keep *All.epub ハーレム乱交 幼い子供達
glossary-review *All.epub
```

## 11. target 假名閘門 + source 原形約束（2026-08-26，事故驅動）【DEPRECATED by 08-26-term-write-boundary-sanitize】

> **DEPRECATED**：本節描述的「雙軌白名單拒收」（type=`口癖` 可保留日文 target，其餘含假名拒收）已於 task `08-26-term-write-boundary-sanitize` 退役。現為**寫入邊界規則校驗**（`validate_target_for_pair`，資料驅動 `LANGUAGE_PAIR_RULES`）：所有寫路徑（analyzer 直寫 / extractor / refiner / manual）的髒 target 一律 reject（回機器可讀原因，`upsert_term` 回 `"rejected"`）；**只驗證不改寫、不拆段，無任何日文寫法例外**。舊 `KEEP_JAPANESE_TYPES` / `_gate_term` / `rules.json` 閘門代碼已移除。本節保留作事故脈絡（因果倒置案例），新契約見 §1.8.4.1 的 target 校驗 SSOT。

### 1. Scope / Trigger
- 事故：extractor 把日文簡稱擴寫入庫（`リモコン → target テレビリモコン`），reviewer 反把譯者正確譯文（電視遙控器）標為違例——因果倒置。
- 觸發：任何改動 `validate_term_input` / 術語抽取 prompt / type 歸一化邏輯的工作。

### 2. Signatures
- `trans_novel/glossary/store.py`：
  - ~~`KEEP_JAPANESE_TYPES = frozenset({"口癖"})`~~【已移除 by 08-26-term-write-boundary-sanitize】— 原「保留日文 target 的類型白名單」雙軌設計已退役；現 `validate_target_for_pair` 對所有 type 一視同仁校驗，含假名/々即 reject，無白名單例外。
  - `_contains_kana(text) -> bool` — 正則 `[ぁ-んァ-ンヴ]`，**刻意不含長音符「ー」**；現供 `validate_target_for_pair` 的 script 檢測使用（不再用於拒收白名單）。**假名判定唯一來源**：需判假名一律 `from .store import _contains_kana`，禁在消費端自寫字符類（2026-09-07 實錘：本地副本 `[ぁ-んァ-ヶ]` 漏 `ヴ`，與 SSOT 漂移，trellis-check 修）。
- prompt 約束三處：GLOSSARY_EXTRACTOR_SYSTEM source 欄位＋抽取原則、analyzer terms source 欄位

### 3. Contracts
- source：必須為章源文【字面出現】的單一原形 token；禁展開簡稱（例：リモコン≠テレビリモコン）、禁前綴修飾、禁括號/斜杠拼接別稱
- target：必須台灣繁體中文慣用譯法；**含假名（JAP/ZH 混寫）或 々 由 `validate_target_for_pair` 在寫入邊界 reject**（回機器可讀原因；只驗證不改寫、不拆段）——無白名單例外（舊「type=口癖 可含假名」已移除）。
- 錯誤形態：`validate_term_input` raise `ValueError("invalid_term_target_kana_not_whitelisted:...")`，與函數既有錯誤形態一致；呼叫端（extractor.py）`except → continue`，管線不中斷

### 4. Validation & Error Matrix
- target 含假名 且 type ∉ 白名單 → ValueError 拒收
- target 含假名 且 type = 口癖 → 放行
- 純中文/純日文漢字 target（部室、東京）→ 不觸發（無假名字符）
- 單獨「ー」→ 不觸發（防誤傷中文破折號寫法）

### 5. Good/Base/Bad Cases
- Good：`{"source":"リモコン","target":"電視遙控器"}` 通過
- ~~Base：`{"source":"セックス","target":"セックス","type":"口癖"}` 通過（白名單內）~~【已退役】純假名 target 現由 `validate_target_for_pair` 回 `forbidden_script` → `upsert_term` 回 `"rejected"`，不再因 `type=口癖` 放行。
- Bad：`{"source":"リモコン","target":"テレビリモコン","type":"物品"}` 拒收（事故重現案例）

### 6. Tests Required
- `tests/test_glossary.py`：Bad case `assertRaisesRegex(ValueError, ...)`；Base/Good 放行；`_contains_kana` 邊界（「ー」False／テレビリモコン True）
- prompt 內容斷言：關鍵約束句存在（リモコン≠テレビリモコン、台湾繁体中文、单一原形 token）

### 7. Wrong vs Correct

#### Wrong（白名單設計陷阱）
```python
# 把「術語/术语」放進白名單——validate_term_claim 會把 物品/ITEM/TERM/術語
# 歸一化為「术语」，事故案例 リモコン(type=物品) 歸一化後同樣命中白名單被放行，
# 閘門直接瓦解。2026-08-26 check 階段實測確認。
KEEP_JAPANESE_TYPES = frozenset({"口癖", "擬音", "術語"})  # 擬音非真實類型=死條目；術語瓦解閘門
```
#### Correct
```python
# 僅保留歸一化後仍存在且語義安全的「口癖」；術語類保留日文需求
# 待先解決 type 歸一化混亂（繁簡/中英並存），另開任務。
KEEP_JAPANESE_TYPES = frozenset({"口癖"})
```

> **Gotcha**：給閘門寫「精確匹配白名單」前，先查 `validate_term_claim` 的 type 歸一化映射——白名單值必須是**歸一化後**仍可區分事故案例的取值，否則閘門形同虛設。

### Deferred（記錄防丟）
- type 歸一化混亂治理（物品/ITEM/TERM/術語→术语 一鍋燉）
- superstring-PK 同詞變體歸併
- 存量 conflict 清洗（112 條）
- reviewer agent_fallback 協議錯誤氾濫（unknown_evidence_ref 等）

---

## 12. 離線術語審計迴圈：glossary-audit 技能（2026-08-26，事故驅動）

> 事故：SSOT 被污染（target 含簡體/々/括號註釋、句子誤當術語），沿翻譯 prompt →
> 審校 prompt → ReviewFixer 三路徑放大成數百段錯誤；當次修復靠會話內 ad-hoc SQL，
> 不可重放。本節固化可重放流程。

### 契約

1. **修復必須經生成的冪等腳本**（`.opencode/skills/glossary-audit/scripts/glossary_audit.py`
   產出 `repair.py`），**禁止直接對 glossary.db 手寫 UPDATE**。
2. **三種修復動作**（replacements JSON）：
   - `update_target`：`old→new`，db==old 才 UPDATE、已等於 new 則 SKIP、否則 SKIP+警告
   - `merge_alias`：retire `alias_sources` 各條目 + 把它們 append 進主條目 aliases（冪等）
   - `set_aliases`：aliases 整組設為目標值（集合相等則 SKIP）；用於**移除**歧義 alias
     （append-only 的 merge_alias 做不到移除——2026-08-26 柊木さん 雙重匹配事故）
3. **檢測規則即資料**：`rules.json` per-target-lang 配置（禁用標點、annotation_regex、
   source_script_regex、zhconv 字形轉換、variant_whitelist、degen_regex、長度上限）。
   換書換語向只改配置。規則同源供未來 store 寫入閘門使用（單一事實來源）。
4. **純 Python、零 LLM**：本地弱模型/線上審核受限環境均可用。

### Gotcha

- zhconv 會把「台」等共用/變體字誤判簡體——必須配 `variant_whitelist`；
  誤報率 >20% 觸發 stop rule 收窄規則（實測：無白名單時抽查誤報 ~25-30%）。
- 枚舉型短 target 的頓號（`生硬、不自然`）合法——target 禁標點只限句末強標點+括號註釋。
- 跨 review run 重掃會重複計段（各 run 分塊粒度不同）——預設只掃最新 run/latest round。

### 流程入口

```bash
uv run python .opencode/skills/glossary-audit/scripts/glossary_audit.py "<state目錄>" \
  --report out.md --repair repair.py \
  --replacements .opencode/skills/glossary-audit/replacements.example.json
python repair.py          # dry-run
python repair.py --apply  # 須人工批准
```

### 簽名（CLI / replacements JSON / DB）

```text
glossary_audit.py <state_dir>
  [--report <md>] [--repair <py>] [--replacements <json>] [--known-issues <json>]
  [--target-lang <lang>] [--review-run <name>] [--all-runs] [--seed <int>]

replacements.json 條目（三選一，action 必填）：
  {"action":"update_target","source":str,"old_target":str,"new_target":str}
  {"action":"merge_alias","main_source":str,"alias_sources":[str,...]}
  {"action":"set_aliases","source":str,"aliases":[str,...]}

repair.py：生成物，內嵌動作表；--apply 前必先 dry-run（預設即 dry-run）
```

### 校驗與錯誤矩陣

| 條件 | 行為 |
|------|------|
| replacement 缺必要鍵 / alias_sources 非字串陣列 / main_source 出現在 alias_sources | 生成期 stderr 報錯，exit 1 |
| action 不認識 | 生成期報錯 exit 1 |
| update_target 且 db==old_target | APPLY |
| update_target 且 db==new_target | SKIP（冪等重跑無副作用） |
| update_target 且 db 兩者皆非 | SKIP+警告（已被改，須人工介入） |
| merge_alias 主條目不存在 | SKIP 全組（不 retire 別名——check 階段補的前置校驗） |
| set_aliases 且集合相等（順序不拘） | SKIP |
| set_aliases aliases 含非字串 | 生成期報錯 |

### Good/Base/Bad

- **Good**：`update_target` old 命中 → 更新；重跑 apply 全 SKIP，零寫入
- **Base**：只跑審計不出 repair（`--report` 單獨用），僅讀 db 與 reviews
- **Bad**：繞過 repair.py 直接 `sqlite3 ... UPDATE glossary SET target=...`
  ——不可重放、無 before 校驗、破壞冪等語意；2026-08-26 之前的事故修法即此反例

### 測試要求（write-gate 子任務落地時）

- 冪等性斷言：同一 repair.py apply 兩次，第二次零 UPDATE（逐動作 SKIP）
- merge_alias 主條目缺失 → alias 條目仍為原 status（不被 retire）
- set_aliases 移除歧義 alias 後，審計重跑該 source 不再雙重匹配
- rules.json 變體白名單生效：「台」不出現在任何簡繁混雜違例清單

---

## 13. SSOT 寫入閘門：污染條目隔離（08-26-glossary-write-gate，事故驅動）

> 事故：extractor 把污染條目（target 含簡體/々/括號註釋、source 為整句誤當術語）
> 直接寫入 SSOT 生效狀態，沿翻譯→審校→ReviewFixer 三路徑放大成數百段錯誤。
> §11 只攔「假名 target / 超長 source」（raise 拒收），但簡體/々/括號註釋漏網。
> 本節在 SSOT 入庫邊界加**確定性隔離閘門**：污染條目不進 `ok`，改標 `conflict`
> 並於 note 附機器可讀標記，原始 source/target 照存待人工複審（符合 LLM 輸出保護
> 原則的 glossary 例外精神——只約束 SSOT 鍵位，不截斷描述性欄位）。

### 1. Scope / Trigger

- 觸發：任何改動 `validate_term_claim` / `_gate_term` / `rules.json` / 抽取 prompt 的工作。
- 與 §11 分工：**§11 = raise 拒收**（kana target 非白名單、source 超長）；**§13 = 隔離標記**
  （簡體 target / 々 / 括號註釋 / 句長 source 標記）。兩者互補，不重疊。

### 2. Signatures

- `trans_novel/glossary/store.py`：
  - `_gate_term(source, target, *, term_type="", note="") -> tuple[str, str]` — 回傳
    `("ok", "")` 或 `("conflict", "[gate:xxx]...")`。
  - `_load_glossary_rules()` / `_GLOSSARY_RULES` — 載入 `.opencode/skills/glossary-audit/rules.json`
    （與 §12 同一份單一事實來源）；缺檔時回退內嵌 `_BUILTIN_GLOSSARY_RULES`。
  - `_is_cjk_ideograph(ch)` / `_contains_kana`（§11）輔助判定。
- 閘門**僅掛在 `validate_term_claim` 收斂邊界**（extractor/refiner/manual 三路徑皆經此），
  **不放 `upsert_term`**——seed_glossary 直接 `upsert_term` 日文專名（target==source，無 kana）
  會被 `target_simp`/`target_script` 誤傷成 conflict，破壞既有 seed 行為（2026-08-26 實測
  `綾小路→绫小路` 被 `target_simp` 誤標、`フランス書院` 被 `target_script` 誤標）。

### 3. Contracts

- 污染條目 → `status='conflict'` + `note` 前綴機器可讀標記；**原始 source/target 原樣寫入**（不 raise、不截斷）。
- 合規條目 → 行為與現狀完全一致（零迴歸），`status` 不受閘門影響；污染條目即使
  同 source/target 已存在，也必須由 `ok` 轉 `conflict`，不可因 upsert 的同 target
  合併分支繼續生效。
- 標記格式（可多個並存，空格分隔）：
  - `[gate:source_form]` — source 含禁用標點 / 超過 max_len（與 §11 超長 source 同源規則，§11 raise 優先）
  - `[gate:target_shape]` — target 含 annotation_regex / 禁用標點 / 超過 max_len
  - `[gate:target_script]` — target 含 `source_script_regex`（々 / 假名）；`type ∈ KEEP_JAPANESE_TYPES` 跳過（與 §11 白名單一致）
  - `[gate:target_simp]` — zhconv 轉繁後與原 target 不同（簡體/變體）；命中 `variant_whitelist` 不標
  - `[gate:target_degen]` — target 命中 `degen_regex`
- 規則值（禁用標點、regex、max_len、variant_whitelist、degen_regex）全部來自 `rules.json`，
  **禁止在 store.py 硬編碼第二份**（單一事實來源，對齊 §12.3）。

### 4. Validation & Error Matrix

| 條件 | 行為 |
|------|------|
| §11 已 raise（kana target 非白名單 / source 超長） | 閘門不達（validate_term_input 先拋） |
| target 含 々 / 假名 且 type ∉ 白名單 | conflict + `[gate:target_script]` |
| target 含 `（...）` 括號註釋 | conflict + `[gate:target_shape]` |
| target 為簡體（zhconv 轉繁改變，非白名單） | conflict + `[gate:target_simp]` |
| target 命中 degen_regex | conflict + `[gate:target_degen]` |
| source 含禁用標點 / 超過 max_len | conflict + `[gate:source_form]` |
| 全部通過 | ok，note 不改動 |

### 5. Good/Base/Bad Cases

- **Good**：`{"source":"与野","target":"与野"}` → conflict + `[gate:target_simp]`（簡體），原值照存
- **Base**：`{"source":"波多江","target":"波多江"}` → ok（繁體專名，無 kana）
- **Bad**：`{"source":"柊木","target":"靜音"}` 被誤標 conflict — 不應發生（零迴歸斷言）

### 6. Tests Required

- `tests/test_glossary.py`：
  - `_gate_term` 單元：五種標記各自觸發；合規回 `("ok","")`
  - 經 `validate_term_claim(writer="manual")` 入庫：污染 → `get_term().status=="conflict"` 且 source/target 原樣；合規 → `status=="ok"` 且 note 不動
  - 先以既有 `ok` 條目模擬存量污染，再經同 target 的 claim/upsert：必須轉
    `conflict` 並保留 `[gate:...]` 標記（不能只保護新 insert）
  - 冪等：同 target 二次入庫，conflict 仍 conflict、ok 仍 ok（不誤翻）
  - 與 §11 不重疊：kana 非白名單 → `validate_term_claim` raise（非 conflict）

### 7. Wrong vs Correct

#### Wrong（閘門位置錯）

```python
# 把 _gate_term 掛在 upsert_term 頂端——seed_glossary 的日文專名
# （target==source，無 kana）被 target_simp/target_script 誤標 conflict，
# 破壞既有 seed 行為，92 個既有測試迴歸。
def upsert_term(self, term, ...):
    gated, note = _gate_term(term.source, term.target, ...)
    if gated == "conflict":
        term = replace(term, status="conflict", note=note)
    ...
```

#### Correct

```python
# 閘門只在 validate_term_claim 收斂邊界（extractor/refiner/manual 三路徑），
# seed_glossary 直接 upsert 不受影響。
def validate_term_claim(self, term, writer, ...):
    validated = self.validate_term_input(term, ...)
    gated, note = _gate_term(validated.source, validated.target, ...)
    if gated == "conflict":
        validated = replace(validated, status="conflict", note=note)
    return validated
```

> **Gotcha**：zhconv 對日文漢字（如 `绫小路`）會轉出台灣繁體變體，導致 `target_simp`
> 誤報——這正是 §12 強調 `variant_whitelist` 的原因。store 閘門**不內建白名單**，
> 直接吃 `rules.json` 的 `variant_whitelist`；換書換語向只改配置，不動程式。
> 若某書 variant_whitelist 不足導致專名誤標，擴 rules.json 而非在 store 加例外。

---

## 14. analyzer 術語收錄準則：裁決需求測試（2026-08-29，task `08-29-analyzer-term-criteria`）

> 實證：`state/…_All.v5_bad/term.json` ch4 共 21 條，8 條噪音（満員電車/大教室/
> キャンパス/校舎/大学ノート/板書/ベンチ/講義——譯者無對照表也譯得一樣）；同時
> 漏抓兩條實際造成誤譯的解析型術語：`はうあーゆー`（音寫英語 How are you）被拆成
> 「はうあー＋人名悠」譯成「你好 悠！？」；`ヤマトナデシコ`（大和撫子，文化套語）
> 被當人名音譯成「大和那德子」。根因 = analyzer prompt 純 recall 極大化
> （「尽量找全」+「物品」邀請），無排除準則、無解析型必收類別。

### 契約

- **單一收錄測試**：沒有這條的譯者，會不會 (a) 前後譯名不一致，或 (b) 解析錯
  （誤當人名/誤拆音節）？準則是「裁決需求」，**不是罕見度**（防誤殺：全裸 像
  常用詞但命中 (a)，必收）。
- **必收**：人名/地名/組織、R-18 性語彙、本書虛構設定、招式/咒語（既有不動）+
  新增三類：(a) 音寫/片假名轉寫外語、刻意變形發音——note 須還原實際語句與語感，
  target 給 $tgt_label 擬態譯法；(b) 易誤判為人名的文化套語/慣用句——note 須寫明
  實義；(c) 常駐角色反覆出現的咬字/變形發音模式。
- **排除**：現實世界常見物品/場所/設施、日常寒暄、普通名詞（教室/長凳/筆記本/
  校舍等譯者不需裁決者）。
- **SSOT 位置**（prompts.py 三常數，改準則只動這裡）：
  `_ANALYZER_ENTITY_FIELDS` terms note 欄（音寫還原要求）、`_ANALYZER_FILL_RULE`
  （寧缺毋濫 + 收錄測試句）、`ANALYZER_CHAPTER_SYSTEM` terms 任務框（收錄/排除
  準則全文）。書級 `ANALYZER_SYSTEM` 經共用常數自動生效，無重複定義。
  `GLOSSARY_EXTRACTOR_SYSTEM` 另有自己的排除句（「不要抽普通寒暄…常见词汇」），
  兩處各自成立，不互相替代。

### Wrong vs Correct

#### Wrong（回退成純 recall 極大化）
```python
# 「人名、地名、专有名词尽量找全」+「terms：专名/招式/物品/设定等」
# → 物品/場所噪音灌庫，解析型術語（音寫/套語）反而漏抓 → 誤譯放大
```
#### Correct（裁決需求測試）
```python
# 必收=譯者需裁決者；排除=不需裁決的日常通用詞；
# 音寫/套語必收且 note 還原實義——防誤當人名/誤拆音節
```

> **未來 AI 不得**把準則改回「尽量找全」；不得為「救噪音條目」刪排除句；
> 也不得新增任何長度丟棄邏輯（守 `llm-output-preservation.md`）。

---

## 15. 人治術語閉環：glossary manual review loop（2026-09-02，task `09-02-glossary-manual-review-loop`）

### 1. Scope / Trigger
- Trigger：pipe_p1 後逐 term 人審（uniqued worklist + grep per-occurrence 選號 + manual_dict/alias/canonical 同步 + retire sweep），需跨 glossary/canonical/NLP 三 SSOT。
- 域鐵律：glossary=term 級、nlp=occurrence 級。occurrence 命令（grep / fix / `<X-NER>` 渲染）歸 `nlp` 域；term 命令（export/retire/mark-nonreviewed/import）歸 `glossary` 域。

### 2. Signatures
```python
# trans_novel/glossary/export.py
def export_candidates(run_dir: str, glossary_db_path: str, *, pair: str = "ja->zh-TW") -> str  # → glossary_candidates.csv path

# trans_novel/glossary/store.py
def mark_all_nonreviewed(self) -> int  # UPDATE keep=0

# trans_novel/nlp/grep.py
def grep_term(term: str, run_dir: str, *, skip_reviewed: bool = True) -> list[dict]
def parse_selection(raw: str, total: int) -> list[int]  # "1,3-5,a/r" svn-resolve

# trans_novel/glossary/review_loop.py
def fix_all(store, *, term, type="", subtype="", note="", gender="",
            alias_to="", selected=None, run_dir=None,
            target="", reading="", aliases="", status="", provenance="human") -> FixResult
def retire_unreviewed(store) -> int  # R4：跳過仍有未決衝突（term_conflicts resolved=0）的詞

# trans_novel/nlp/apply.py (SSOT)
def apply_manual_ner(runstore, entries) -> None  # 全量重寫 source_annotated

# CLI (book 皆源檔路徑，_runstore_for；occurrence 歸 nlp，term 歸 glossary)
nlp grep <epub> <term> [--skip-reviewed | --all]
nlp-fix fix <epub> <term> [--type/--subtype/--note/--gender/--alias-to
        /--target/--reading/--aliases/--status/--provenance
        /--extra/--female/--male/--unknown] [--all | --no-grep | --idx <ch>/<seg>/<occ>]
glossary mark-nonreviewed <epub>
glossary export <epub>
glossary retire <epub>
glossary import <epub> [--from <csv>] [--to-candidate]
nlp-fix export <epub>
nlp-fix import <epub> [--from <csv>] [--candidate]
```

> **命令搬遷（task `09-08-nlp-fix-export-import`）**：
> - `nlp-fix export` = 同書 fix 包匯出（含 `idx` occurrence）→ `nlp_fix_pack.csv`（`export.export_candidates(..., filename="nlp_fix_pack.csv")`；`glossary export` 行為零變更）。
> - `nlp-fix import`（默認 `<run_dir>/nlp_fix_pack.csv`）= 同書回放（upsert db + 按 `idx` 重套 NER）；`--candidate` = 跨書 term merge（丟 `idx`/`grep_count`，併入目標書 `glossary_candidates.csv`，不碰 db/annotation）。
> - `glossary import` 已退為 deprecated shim（警告後委派同邏輯；`--to-candidate` ≡ `--candidate` 語義）。實作本體在 `trans_novel/nlp/fix_io.py`（`import_pack` / `merge_pack_to_candidates` / `parse_idx_list`），`cli.py` 只留薄 wrapper——`_write_selected_occurrences` 本體不搬（import 與 `fix` 共用語義）。

> **命令重命名 + NER 參數清理（task `09-03-ner-record-grep-reviewed`）**：
> - `nlp fix-all` 重命名為 `nlp fix`；舊 `nlp fix`（fix-nlp 風格，TOK/POS/NER 重對齊）**刪除**（非保留 DEPRECATED）。
> - 2026-09-10（`09-10-nlp-fix-ore-brainstorm`）：`nlp fix` 再併入 `nlp-fix` 群組，成 `nlp-fix fix`（與 `nlp-fix export`/`import` 同群）；`nlp fix` 命令名自此退役。
> - NER 標注語意改由 glossary `--type`（`+`/`subtype`）承載：移除 NER 覆寫 `--to`/`--label`/`--tag` 與 TOK/POS 覆寫 `--tok`/`--pos`；**保留** `--extra`（X-NER `extra` 屬性來源）與 `--idx`（單錨點，自 fix-all 沿用）。
> - NER `label` 由 `nlp-fix fix` 自 glossary `--type`（`+`/`subtype`）派生寫入 `manual_dict.ner`；`nlp grep` / `nlp-util --grep --skip-reviewed` **保持唯讀**，不標記 reviewed（reviewed 由 `nlp-fix fix` 閉環寫 `ner_candidates.csv` + `manual_dict.ner`）。

### NER 記錄指南（`nlp/ch*.nlp.json` sidecar）

- **結構**：`state/<book>/nlp/ch<N>.nlp.json` 是 NER 標注的 SSOT sidecar，由 `prepare-nlp`/`review-nlp` 產生。每章含 `segments[]`，每段含 `tok[]`（token 列表）、`pos[]`（POS 標籤）、`ner[]`（NER 實體）、`sentences[]`（句切分）。
- **用途**：`apply-nlp` 把 `manual_dict.ner` 的 reviewed NER 渲染進 `chapter.json` 的 `source_annotated`（`<X-NER type="{TYPE}[/{SUBTYPE}]" gender="{GENDER}" extra="{EXTRA}" alias-to="{ALIAS_TO}">surface</X-NER>`；空屬性省略，`note`/`target` 不進 X-NER）。
- **reviewed 標記**：`nlp-fix fix` 閉環（grep 選號 → 寫 `manual_dict.ner` + `ner_candidates.csv` reviewed=true）承擔；`nlp grep` / `nlp-util --grep --skip-reviewed` 僅唯讀預覽，已審段（`manual_dict.ner` occurrences）在 `--skip-reviewed` 跳過。

> **Gotcha（`--skip-reviewed` 跨術語連坐，2026-09-13 修復 nlp-util + nlp grep 兩處）**：
> 兩個唯讀預覽命令都曾有**跨術語連坐** bug，根因相同：**reviewed 的 occurrence 序號是「該 surface 在段內第 k 次出現」，故 `(chapter, segment, occurrence)` 序號會跨 surface 碰撞**；而**字元區間不碰撞**（梅屋敷 與 龍田川虎太郎 在段內字元偏移不同）。正確跳過須基於**字元區間重疊**，而非 occurrence 序號或 surface 精確比對。
> - `nlp-util --grep`（util.py `nlp_util_scan`）：舊碼建 reviewed 集合只用 `(chapter, segment)` 二元組（段級），任一術語在該段已審就整段跳過 → 他詞連坐。修法：對每段把 reviewed NER 的 surface 在 `search_text` 上 `find` 第 k 次出現取**字元區間**，grep 命中區間與其重疊才跳過。回歸：`tests/test_nlp_util.py::test_nlp_util_scan_skip_reviewed_ignores_other_term`。
> - `nlp grep`（grep.py `grep_term`）：舊碼 `reviewed_keys` 用 `(chapter, segment, occurrence)` 三元組（缺 surface）→ 跨 surface 碰撞；中間版加 surface 成四元組（仍要求 `surface==term` 精確，審 龍田川虎太郎 不遮蔽 grep 龍田川）。最終修法同 nlp-util：取 reviewed NER **字元區間**，grep 命中區間重疊才跳過。實證：ch11 seg51 `梅屋敷`（已審）與 `龍田川虎太郎`（已審）字元偏移不同，互不遮蔽；審 龍田川虎太郎 後 grep 龍田川（其子串）同區間 → 跳過。回歸：`tests/test_glossary_review_loop.py::TestGrepTerm::test_grep_skips_reviewed_per_surface_not_cross_term`。
> - **不變式**：skip 必須基於**字元區間重疊**（在 stripped/clean 文本上 `find` 定位），不能基於 `(ch,seg,occ)` 序號（per-surface 會碰撞），也不能基於 `surface==grep` 精確比對（審全名不遮蔽其子串 grep）。

### Common Mistake: reviewed skip 用 occurrence 序號 / surface 精確比對 → 跨術語連坐或子串不遮蔽

**Symptom**: `--skip-reviewed` 隱藏未審術語；或審了全名 `龍田川虎太郎` 後 grep 其子串 `龍田川` 仍顯示；`nlp-fix fix <term>` 報 `occurrences=0` 即使該詞在源文存在。

**Cause**: occurrence 序號是「該 surface 在段內第 k 次出現」，`(chapter, segment, occurrence)` 三元組跨 surface 碰撞；`surface==grep` 精確比對又讓「審全名不遮蔽子串 grep」。兩者都錯。

**Fix**: skip 基於**字元區間重疊**——對每段把每個 reviewed NER 的 surface 在 clean `search_text` 上 `find` 第 k 次出現，取 `(start, start+len(surface))` 區間；grep 命中區間與任一 reviewed 區間重疊即跳過（重疊 = `not (rend <= rs or rstart >= re)`）。

**Prevention**: reviewed SSOT 的 skip 一律用字元區間重疊，不用 `(ch,seg,occ)` 序號、不用 `surface==grep` 精確比對。

**Validation / Error Matrix**:
- `(ch,seg,occ)` 三元 key → 跨 surface 碰撞（梅屋敷 遮蔽 龍田川虎太郎）→ 改字元區間重疊。
- `(ch,seg,occ,surface)` 四元組 + `surface==term` 精確 → 審 龍田川虎太郎 不遮蔽 grep 龍田川 → 改字元區間重疊。
- 字元區間重疊 → 梅屋敷 / 龍田川虎太郎 偏移不重疊互不遮蔽；審 龍田川虎太郎 後其子串 龍田川 同區間被遮蔽（符合預期）。

**Wrong vs Correct**:
```python
# Wrong（grep.py 舊碼）：三元組缺 surface，跨 surface 碰撞
reviewed_keys = {
    (row["chapter"], row["segment"], row["occurrence"])
    for row in read_ner_candidates_csv(csv_path)
    if row.get("reviewed")
}
if skip_reviewed and (ci, seg.index, occ) in reviewed_keys:
    continue

# Wrong（中間版）：四元組但 surface==term 精確，審全名不遮蔽子串 grep
reviewed_keys = {
    (row["chapter"], row["segment"], row["occurrence"], row.get("surface"))
    for row in read_ner_candidates_csv(csv_path)
    if row.get("reviewed")
}
if skip_reviewed and (ci, seg.index, occ, term) in reviewed_keys:
    continue

# Correct：字元區間重疊（nlp-util / nlp grep 通用）
reviewed_spans = []  # 本段 reviewed NER 字元區間
for surf, occ_k in reviewed_occ.get((ci, seg.index), []):
    s = -1
    for _ in range(occ_k):
        s = search_text.find(surf, s + 1)
        if s == -1:
            break
    if s != -1:
        reviewed_spans.append((s, s + len(surf)))
if skip_reviewed and any(not (rend <= rs or rstart >= re) for (rs, re) in reviewed_spans):
    continue  # grep 命中 (rstart, rend) 與 reviewed 區間重疊 → 跳過
```

**Tests Required**:
- `tests/test_glossary_review_loop.py::TestGrepTerm::test_grep_skips_reviewed_per_surface_not_cross_term` — 同段兩 surface 各 occurrence=1，其中之一已審不得遮蔽另一個；且審全名不遮蔽子串 grep 的獨立段。
- `tests/test_nlp_util.py::test_nlp_util_scan_skip_reviewed_ignores_other_term` — manual dict 標 `梅屋敷` 已審於 (1,0)，grep `world` 仍渲染（字元區間不重疊）。
- 回歸：`tests/test_glossary_review_loop.py` + `tests/test_nlp_util.py` 全綠。

- **敬稱/頭銜（女史/先生/さん）**：依 NER guideline，敬稱放 NER 標籤**外**——`<X-NER type="PERSON">大海渡</X-NER>女史`（flow-diagrams.md:897 實證 `<PERSON>羽根田</PERSON>先生`）。核心名進標籤，頭銜留標籤外。
- **alias 關係**：`大海渡女史` 是 `大海渡` 的別名 → 用 `--alias-to 大海渡` 建立 canonical 簇 + glossary.db aliases 雙寫（非 `--to` 異構 surface 標注）。

### Ruby 注音匹配契約（2026-09-13，`09-13-ruby-fix-minimal`）

- ** asymmetry（根因）**：`chapters/*.json` 段 `source` 保留 ruby 注音
  （`梅〘うめ〙屋〘や〙敷〘しき〙`）；NLP sidecar `ch*.nlp.json` 的 `tok`/`sentences`
  已剥注音（clean）。故「掃 `chapters/*.json` raw source」的通道（`grep_term`、
  `apply-nlp` 的 `locate_surface_*`）在 ruby 原文上 `source.find(clean_surface)`
  必失敗（`nlp-fix fix ... --canonical` 報「未找到」）；而掃 sidecar 的通道
  （`nlp-util --grep`、`nlp fix --grep`）因已剥注音而正常。
- **匹配空間**：所有「找 surface」一律在 **剥注音後的乾淨文本** 上做（`epub_reader.strip_ruby_markers` 為 SSOT，勿在 `glossary/store.py` 另寫副本）；最終 `offset` 須經 `epub_reader.ruby_clean_to_bearing(source, clean_off)` 還原回帶 ruby 原文偏移，供 `render_source_annotated` 切片（否則替換會截斷注音、錯位後續 segment）。
- **`is_partial` 判準**：`collect_surface_variants` 的 `is_partial` 須對 **乾淨文本** 比較（`"".join(tok) != strip_ruby_markers(source)`），不可對 `source` 直接比——ruby 原文 `join(tok) != source` 屬正常，否則每個 ruby 段都被誤判為錯切（render-only）。
- **API**：`locate_surface_occurrence` 保留舊 `int` 契約（回傳 bearing 起始偏移）；新呼叫端（apply-nlp）用 `locate_surface_span` 取 `(bearing_start, bearing_end)`，確保 end 涵蓋注音結尾。
- **不變**：`chapter.json` `source` 仍存 ruby 原文（存檔格式不動）；標籤內文 `surface` 為 clean（注音僅見於原始 source，譯者讀 `source_annotated` 時注音被 tag 包掉）。

#### Validation & Error Matrix
- `source.find(clean_surface)` 於 ruby 原文 → `-1` → `grep_term`/`segment_surface_spans` 漏命中（**此即 2026-09-13 前 bug**）；改 `strip_ruby_markers(source).find(clean_surface)`。
- `locate_surface_span` partial 分支驗證 `clean_source[pos:pos+len(surface)] == surface` 失敗 → `None`（跳過，不靜默錯標）。
- `render_source_annotated` 用 `end = abs_off + len(surface)`（clean 長度）於 ruby 原文 → 切片截斷注音、後續 segment 錯位；改 `locate_surface_span` 取 `end`（bearing，涵蓋注音）。
- `is_partial = "".join(tok) != source`（ruby 原文）→ 永遠 `True` → 每 ruby 段誤判錯切；改對 `strip_ruby_markers(source)` 比較。

#### Good / Base / Bad Cases
- Good：`source="梅〘うめ〙屋〘や〙敷〘しき〙"`、`surface="梅屋敷"` → `segment_surface_spans` 回 1 span，`offset=ruby_clean_to_bearing(src,0)=0`（梅 位置），`window=["梅屋敷"]`。
- Base（無 ruby，行為不變）：`source="梅屋敷"`、`surface="梅屋敷"` → `offset=0`，`is_partial=False`，`locate_surface_span` 回 `(0,3)`。
- Bad（舊實作）：ruby 原文直接 `find` → 空命中；`is_partial` 全 `True`；`render` 切片截斷注音。

#### Tests Required（斷言點）
- `tests/test_nlp_surface.py::TestRubyBearingSource`：
  - `test_segment_surface_spans_finds_ruby`：`spans[0]["offset"] == source.find("梅")`。
  - `test_collect_variants_ruby_not_partial`：`variants[0]["is_partial"] is False`；`occurrences == [{ch:11,seg:32,occ:1}]`。
  - `test_locate_surface_span_covers_ruby`：`source[start:end] == "梅〘うめ〙屋〘や〙敷〘しき〙櫻〘さくら〙子〘こ〙"`；`render_source_annotated` 輸出 == 原文前綴 + tag + 原文後綴。
  - `test_locate_surface_occurrence_back_compat`：舊 `int` 契約回傳 bearing 起始偏移。
- `epub_reader.ruby_clean_to_bearing` 單元：clean_off 落在字元間 → 取隨後 bearing 位置；`clean_off >= len` → `len(source)`；無 ruby 直通。

### 3. Contracts
- CSV（export_candidates）：每 surface 一行（NFKC+casefold 去重），**14 欄 + idx + grep_count**
  `term,target,reading,type,subtype,gender,aliases,note,status,extra,alias_to,keep,idx,grep_count`。
  - glossary.db 優先（target/reading/aliases/status 以 SSOT 為準），analysis 僅補 type/subtype/gender/note/extra/alias_to 空缺欄。
  - `idx` = occurrence 錨點清單 `ch:seg:occ` 以 `;` 連接（取自 `nlp_dict.manual.json` ner 段），供 import 重套；無 manual dict 或 term 無 occurrence 時為空。
  - `grep_count` = term 在全書 `chapters/*.json` 段 source 中的總出現次數（`_count_term_occurrences`：掃全書段 `source.count(term)` 累加）。CSV 預設按 `grep_count` 降序排列（高頻 term 優先）。
- `fix_all` keyword-only → `validate_term_claim(writer="manual")` → **`build_canonical_update` 純函數在記憶體中計算+驗證 canonical 變更**（P1-b：衝突/未註冊即拋，避免半寫）→ 通過後才 `upsert_term(validated, manual=True)` + `merge_absorb(alias_to, aliases=[term])`（glossary.db `X.aliases` 受信源）→ 最後 `save_canonical(built_canon)` + 僅選集 `_write_selected_occurrences(selected)` + `_apply_nlp_rerun(run_dir)`（冪等）。**2026-10-01 R2 解耦：保存不設 keep**（`keep_set=False` 恆定）——keep 改由 Web confirm/unconfirm 端點承載確認語意（見 `speech-web.md` §17）；CLI `glossary-keep` 仍可顯式標記。
  - **P1-a（alias-to 以 master 已註冊簇定位 field）**：`build_canonical_update` 在 alias-to 模式（source != canonical_name）以 `canonical_name` 已存在的簇（`characters` 或 `terms`）定位 field，**不再靠 source/type 推測**；self-master 模式（source == canonical_name）才用 type 推導 field。
  - **衝突偵測僅掃描目標 field 簇**（跨簇同名合法，不誤報）。
  - `set_canonical_mapping` 為薄包裝（load → `build_canonical_update` → save）。
  - `canonical edit` 子命令改調 `build_canonical_update(canon, source, canonical_name, type_, error_on_conflict=False, require_registered=False, extra_aliases=aliases)` → `save_canonical`（保留舊語義：可新建 master、衝突作為解鈴入口、`--alias` 值經 `extra_aliases` 一次寫入）。
  - `upsert_canonical_alias` 已刪除（零 caller）。
  - **canonical 兩種操作語意（move / rotate；2026-09-23 起 plain fix 不再守門）**：
    - **self-master（`--canonical`，source==canonical_name）**：若 source 當前是別 master 的 alias → **旋轉提升**（source 成新 master，舊 master 降為 alias 並併入其餘 aliases）；否則新建/掛載 master。**不經衝突閘**。self-alias（aliases 含自身）冪等忽略，寫時順手清理。
    - **alias-to（`--alias-to Y`，source!=Y）**：若 source 本身是 master key（**H1**）→ **MOVE 不 DELETE**（source 的 aliases 搬至 Y，source key 移除）；若 source 已是別 master 的 alias → **搬移**（從舊 master 移除、掛到 Y，不再報衝突，等同 canonical edit）；否則 attach 為 Y 的 alias。master 未註冊 → Exit 2（tip 先 `--canonical`）。
    - **plain fix（無 `--canonical`/`--alias-to`）**：直接 upsert alias 行字段（target/type/note/gender），身份關係不變；**不再 400**（2026-09-23 `09-23-fix-canonical-selfalias-editable` 刪除守門：plain fix 從不寫身份文件，只 `upsert+keep`，擋 alias 行編輯與 per-alias 獨立譯名模型衝突）。
    - `type_="auto"`（canonical edit / plain 無 type）→ field 按 source 當前所在簇推斷（**H2**），不跨簇。
  - **partial override（manual 顯式覆寫路徑）**：`upsert_term(validated, manual=True)` 走顯式覆寫分支——提供欄位覆蓋 glossary.db 該 entry（target/reading/type/subtype/gender/note/aliases/status/provenance），**不標 conflict、不保留舊值**（回傳 `replaced`）；未提供欄位保留 DB 原值（新 term 用預設 type=TERM/status=ok/provenance=human）。合併後讀回完整 `GlossaryTerm` 傳 `_write_selected_occurrences`。
  - `--idx <ch>/<seg>/<occ>` 單錨點：解析後**早退校驗錨點存在於 NLP sidecar**（`_nlp_anchor_exists`：sidecar 缺失/segment 不存在/段內出現次數 < occ → 不存在）→ 不存在即 `Exit 2`（不寫 term、不 keep=1）；存在才建 `selected=[{chapter,segment,occurrence}]` 跳過 grep。
  - **重跑刷新既有 manual entry metadata（2026-09-03 P1 修復）**：同 tokens+offset 既有條目合併選集 occurrences 後，用 partial override 後讀回的 `GlossaryTerm` 刷新 `label/tags/type/subtype/gender/note/reading/target/source`；**tags 隨 primary type 重算**（design §3.2：tags 派生自 glossary type——否則 type 變更後 dict_tags 通道與 X-NER render 分歧）；`extra`/`alias_to` 僅當前呼叫明確提供（非空字串）時覆蓋。回歸測試 `tests/test_glossary_review_loop.py::test_fix_all_rerun_refreshes_existing_entry_metadata`（含 type 變更 → tags 重算斷言）。
- alias 雙 write：`大海渡女史 --alias-to 大海渡幸代` 兩行入 canonical 簇（**R2：不再自動 `keep=1`**，確認走 confirm 端點），且 `glossary.db 大海渡幸代.aliases` 含 `大海渡女史`（受信源）。
- `glossary import`：`--from` 預設 `<run_dir>/glossary_candidates.csv`。
  - 同書（無 `--to-candidate`）：逐行 `validate_term_claim(writer="manual")` → `upsert_term` + `set_keep(keep 欄)`；`idx` 非空 → `_write_selected_occurrences` 重套 NER + `_apply_nlp_rerun`（reentrant，重跑結果一致）。**單行非法**（target 含 々/假名 → `validate_term_claim` 拋 `ValueError` 或 `upsert_term` 回 `"rejected"`）→ 跳過該行 + 警告，整批續跑。
   - `--to-candidate`：合併進 `<input>` 書的 `glossary_candidates.csv`（NFKC+casefold 歸一 term 為 key，導入行覆蓋/新 term 追加），**不開 GlossaryStore、不碰 db/annotation**。

### Design Decision: manual 顯式覆寫路徑（`upsert_term(manual=True)`）

**Context**：`upsert_term` 對 target 不同一律走 extractor 衝突保護（保留舊 target + 標 `status='conflict'`）。人工（manual）路徑若復用同一 `upsert_term` 無參數調用，human override 實際不覆蓋——舊 `甲→舊譯` 經 `fix_all(target=新譯)` 後讀回仍是舊譯 + conflict（2026-09-03 oracle 高，state 實證 `与野/静音=conflict`、`全裸生活=provisional`）。

**Options**：
1. 改寫既有 `upsert_term` 主邏輯讓 manual 也覆寫 → 污染 extractor 直寫語意（extractor 仍需衝突保護）。
2. 加 `manual: bool = False` 參數 + 獨立顯式覆寫分支（`replaced`）→ 兩條語意分離，extractor 行為不變。

**Decision**：選 2。`GlossaryStore.upsert_term(term, manual=True)` 在既有条目存在時顯式覆寫 target/reading/type/type_secondary/gender/aliases/first_chapter/note/status/provenance，回傳 `replaced`，**不標 conflict、不保留舊值**。`fix_all`（review_loop.py）改調 `upsert_term(validated, manual=True)`；仍先經 `validate_term_claim(writer="manual")` 收斂（type 白名單 + target pair 規則 + alias 清洗），不繞過校驗。

**Why**：人治閉環需「人工裁決勝過自動抽取」——manual 是最高權威，必須能真正覆寫；extractor 是低權威自動流，需衝突保護避免未確認改寫。兩語意必須分叉，不能共用同一衝突保護分支。

**Extensibility**：未來新增 writer 語意時，沿用「加參數 + 獨立分支」模式，不破壞既有 extractor/refiner 路徑。

### 4. Validation & Error Matrix
| 條件 | 行為 |
|---|---|
| alias_to 同批無此 canonical | Exit 2 `unknown alias target` |
| `--canonical` 與 `--alias-to` 同時 | Exit 2 `canonical/alias-to 互斥` |
| `--canonical` 且 source 已是別 master 的 alias（M≠source） | 旋轉提升（非 Exit）：source 成新 master，M 降為 alias，M 其餘 aliases + M 名稱併入 source aliases；不經衝突閘 |
| plain fix（無 `--canonical`/`--alias-to`）且 term 已是某 master 的 alias | 成功（DB 行更新，身份不變；2026-09-23 起不再 400） |
| `--alias-to` 且 source 已是別 master 的 alias（target 已註冊） | 允許搬移（等同 canonical edit）：source 從舊 master 移除、掛到 target；不報錯 |
| `--alias-to` 且 master 未註冊 canonical.json | Exit 2（raise ValueError+tip：先 `nlp-fix fix <master> --canonical`） |
| alias_to=self 或空 | Exit 2 |
| alias/term 含控字元/超長 | `validate_term_claim` raise → Exit 2 |
| grep 選號越界/空 | Exit 2 |
| 交叉重疊 | `_resolve_ner_overlaps` raise → Exit 2 |
| `--idx` 與 `--all`/`--no-grep` 同時 | Exit 2 |
| `--idx` 格式非 `ch/seg/occ` | Exit 2 |
| `--idx` 錨點不存在於 NLP sidecar（`_nlp_anchor_exists`：sidecar 缺失 / segment 索引無效 / 段內 term 出現次數 < occ） | 早退 Exit 2，不寫 term、不 keep=1 |
| import 單行 target 含 々/假名（pair 規則拒） | 跳過該行 + `[yellow]跳过...[/]`，整批續跑（不 raise、不 Exit） |
| import `upsert_term` 回 `"rejected"` | 同上，跳過該行 |

### 5. Good/Base/Bad Cases
- Good：`大海渡女史 --alias-to 大海渡幸代` 選 3/5 → 3 筆 manual、`source_annotated` 3 段 `<X-NER>`、2 段清空、glossary 雙 keep 去重 1 hit、`glossary.db 大海渡幸代.aliases` 含 `大海渡女史`。
- Base：新詞 `新術語` 無 alias_to → `source_only` 空 target 容忍，後 `nlp-fix fix --term 新術語 --type TERM` 補。
- Bad：整句 source 或 `target` 含假名 → `validate` 直接拒，不寫 manual；import 時該行被跳過而非中斷。

### 6. Tests Required
- `tests/test_glossary_review_loop.py`：選集僅 N 筆、既有 target 保留、partial override、invalid_gender、三閘、canonical both-keep 去重、occurrence 級 skip、渲染冪等、CSV 13 欄+idx、alias 雙 write（glossary.db + canonical）、`--idx` 單錨點、import 冪等、import `--to-candidate` 不碰 db。
- `tests/test_glossary_review_loop_integration.py`：複製 `All.v7_bad` 真書 state 跑全流程（mark→export→fix→apply 冪等→retire→import 往返），原始 state 不變。

### 7. Wrong vs Correct
#### Wrong
```python
fix_all(term, target=term)  # positional + 假 target 覆蓋既有譯法，繞 validate
```
#### Correct
```python
fix_all(store, term=alias, alias_to=canonical, selected=[...], run_dir=run_dir)  # keyword-only, validate, 選集寫，非全量
```

## 16. 術語行注入格式：nlp-fix 全字段 export（2026-09-06，task `09-06-glossary-dump-trim` 返工）

> 首版 trim（全删 gender/note/type_secondary，只留 PERSON/FOREIGN_LANG reading）熵损实锤后返工：
> 全裸书实测 PERSON gender 34/37、FOREIGN_LANG 原語 124/126、IDIOM kind 45/58，
> 而 trim 后三者 ingen prompt 替代路径（term 级字段只经 `render_glossary` 注入；
> 角色级 gender/note 走 `style_brief`/`pragmatics_lock`，glossary-only 人物无覆盖）。
> 证据全文见 `.trellis/tasks/09-06-glossary-dump-trim/research/real-state-evidence.md`。

### 1. Scope / Trigger
- 触发：任何改动 `render_glossary` 行格式、增删注入字段、或给注入加 per-type 门控的工作。
- 规则（主上 0906-1114 定案）：**nlp-fix 会输入的字段，有值必 export，不分 type 门控**。
  nlp-fix 可写 = `target/reading/type/type_secondary/gender/aliases/note/status/provenance`
  （+隐性 `keep`；`first_chapter/updated_at` 不可写，见 exp-3 裁决表）。

### 2. Signatures
```python
# trans_novel/agents/prompts.py:1255-
def render_glossary(terms: list[GlossaryTerm]) -> str
# 行格式：- {source} → {target}({type}[；读音:{reading}][；性别:{gender}][；子类型:{subtype}][；备注:{note}][；状态:冲突])[别名: {aliases}]
# [] = 该字段非空才出现；label 全词中文，禁单字简写（Q5：读/性/类/注/冲一律不得出现）
```

### 3. Contracts
- `reading/gender/type_secondary/note` 非空即渲染，**不分 type**
 （CONCEPT/TERM 带 gender/note/subtype 照出；首版 per-type 门控已废）。
- `note` 全量 export，不截断不解析（实测 max 89 字；守 `llm-output-preservation.md` 描述性字段无上限）。
- 仅 `status=conflict` 标 `；状态:冲突`；`ok` 不标。
- **逐 source 渲染去重（R4，2026-10-22 llm-redundancy-fix）**：同 source 重複
  出現（store 併入/聚簇後遺留）只渲染首現行（`seen_sources` set）——後現行
  不入 prompt（無效字元）；首現行 `status=conflict` 標記保留，去重不消除
  衝突語意。dedup 僅在渲染層（`render_glossary`），判定/儲存層不去重。
- 永不进 prompt：`provenance/keep/first_chapter/updated_at` + `extra/alias_to`
 （后两者走 X-NER/canonical 侧通道，`apply.py:93-104` occurrence 层已带，术语行重复即双注）。
- `terms_active()` 排序 `ORDER BY rowid`（对齐 `all_terms` 前缀缓存契约；`store.py:999-1012`）；
  retired 零注入；DB schema 不动。

### 4. Validation & Error Matrix
| 條件 | 行為 |
|---|---|
| 任一 export 字段为空/空串 | 整段省略（`冷蔵庫 → 冰箱(ITEM)` 无括号后缀） |
| `status=conflict` | 追加 `；状态:冲突`；`ok`/`provisional` 不标 |
| 同 source 出現兩次 | 僅首現渲染、conflict 標記保留（tests/test_glossary_agents.py::TestRenderGlossarySourceDedup） |
| label 出现单字简写（`；读:`/`；性:`/`；类:`/`；注:`/`；冲:`） | 测试失败，当 bug 修 |
| `provenance/keep/first_chapter/updated_at/extra/alias_to` 出现在输出 | 测试失败，当泄漏修 |
| 新增 per-type 门控（如 reading 仅 PERSON） | 违新规则，除非主上明示 |

### 5. Good/Base/Bad Cases
- Good（真实例，全裸书）：`- 波多江 → 波多江(PERSON；读音:はたえ；性别:男；备注:本作男主角…；状态:冲突) [别名: 俺, …]`；
  `- プロパガンダ → 宣傳(FOREIGN_LANG；读音:プロパガンダ；子类型:slang；备注:原語: 英語 propaganda；…)`；
  `- ハーレム乱交三昧 → 群交三昧(IDIOM；读音:…；子类型:cultural_ref；备注:固定表達…)`。
- Base：无元数据条目只剩骨架 `- 冷蔵庫 → 冰箱(ITEM)`。
- Bad：首版 trim 行 `- ゼミ → 研讨课(CONCEPT)` 丢 gender/note/subtype（已返工，不得回退）。

### 6. Tests Required
- `tests/test_glossary.py::test_render_glossary_full_field_export`：无门控（CONCEPT 带三字段照渲染）/
  空值省略 / conflict 标 + ok 不标 / 3 真实实例 / 禁字段零出现 / 单字简写零命中。

### 7. Wrong vs Correct
#### Wrong
```python
reading = f" 读音:{t.reading}" if t.reading and t.type in (TYPE_PERSON, "FOREIGN_LANG") else ""  # per-type 门控：CONCEPT/TERM 的 reading/gender/note 全丢
```
#### Correct
```python
parts = [f"；读音:{t.reading}" if t.reading else "", f"；性别:{t.gender}" if t.gender else "",
         f"；子类型:{t.type_secondary}" if t.type_secondary else "", f"；备注:{t.note}" if t.note else ""]
# 有值必出，不分 type；空值整段省略
```

## 17. `nlp-fix fix --no-db` 全功能減DB + import no-db backup（2026-09-10，task `09-10-nlp-fix-ore-brainstorm`）

> 四輪 brainstorm 定案（round-4：全功能減 DB、所有 options 通吃；round-3：pack `no_db` marker + default import 逐 row backup + DB-backed-wins collision）。
> 證據見 `.trellis/tasks/09-10-nlp-fix-ore-brainstorm/research/`。

### 1. Scope / Trigger
- 觸發：任何改動 `nlp-fix fix --no-db`、pack `no_db` 欄、`manual.json no_db_terms`、import backup/collision 的工作。

### 2. Signatures
```python
# trans_novel/nlp/fix_io.py
CANDIDATE_FIELDNAMES = [  # 14 欄（含 no_db）
    "term", "target", "reading", "type", "subtype", "gender", "aliases",
    "note", "status", "extra", "alias_to", "keep", "idx", "no_db",
]
def validate_pack_row(row: dict) -> str | None: ...  # 免 store pack-style validator
def import_pack(...) -> tuple[upserted, ner_applied, no_db_claims, collisions, skipped]: ...
# CLI
nlp-fix fix <book> <term> --no-db [--idx/--all/--no-grep + 全部 metadata flags]
nlp-fix import <book> [--from <csv>]  # 無 --no-db flag，逐 row backup
```

### 3. Contracts
- `nlp-fix fix --no-db`：接受全部 fix options，跳過 store 建構／`validate_term_claim`／upsert／`set_keep`／DB alias merge，但仍經 `validate_pack_row` 校驗欄位；未綁 anchor claim → `manual.json no_db_terms[]`，已綁 → `ner[]`（均 `no_db=true`）+ reviewed CSV + rerender；無 term-level keep；`--no-grep` 只寫 claim（仍 canonical + rerender）；`--alias-to`／`--canonical` 在 `--no-db` 下跳過一切身份合併（不調 `set_canonical_mapping`：`glossary.db`／`analysis.json`／`canonical.json` 零寫入，`canonical_updated=False`；2026-09-19，此前 `--alias-to` 保留 `canonical.json` 半句已作廢）——只寫選集 NER（`alias_to` 照帶）+ rerender；`TERM` 必填（空 term 經 `validate_pack_row` 回 `missing_term` → Exit 2）；`--all` 先印 count，cap 200。`nlp-fix` 整組免 LLM API key 檢查（export/import/fix 皆無 LLM 呼叫）。
- entry identity = 顯式 `no_db=1`，禁以「DB 查無 term」判斷；舊 pack 缺欄視 normal。
- default import：normal 照舊；`no_db=1` 不建 store，只存 claim／materialize／批末 rerender；無 idx 僅 backup claim；`--candidate` 不變。
- collision：DB-backed wins，與順序無關；回報 requested／applied／skipped／collision。

### 4. Validation & Error Matrix
| 條件 | 行為 |
|---|---|
| DB path 空 term | Exit 2（非 raw `invalid_term_source_length:0`） |
| `--no-db` 空 term + `--idx` | Exit 2（禁靜默忽略） |
| `--all --no-db` 超 cap 200 | 停止並提示分批 `--idx` |
| invalid metadata／anchor／collision | 跳過該 row，不猜測寫入 |
| `--candidate` + no-DB replay | 不做（跨書只合併 candidate CSV） |

### 5. Good/Base/Bad Cases
- Good：`fix --no-db --idx` 寫 `no_db=true` entry + reviewed row，DB byte-identical；export→import 回放冪等。
- Base：`fix --no-db` 無 `--idx` 純 render 既有 manual NER。
- Bad：`--no-db` 空 term + `--idx` 靜默成功（已修為 Exit 2，不得回退）。

### 6. Tests Required
- `tests/test_nlp_fix_io.py::TestValidatePackRow`（valid／缺 term／控制字元／超長／kana／alias_to-self）。
- `::TestImportPackNoDb`（claim backup＋DB 不動＋冪等、idx materialize、collision DB-wins、舊 pack 視 normal、skipped 計數）。
- `::TestExportNoDbRows`（兩類 `no_db=1` rows 匯出）。

### 7. Wrong vs Correct
#### Wrong
```python
if not store.get_term(term): is_no_db = True  # 以 DB absence 猜 entry kind：DB 狀態隨時間變，不能當類型
```
#### Correct
```python
is_no_db = (row.get("no_db") == "1")  # 顯式 marker；舊 pack 缺欄 → normal
```

## 20. `terms_in` alias 鍵止血（2026-10-24 `10-24-terms-in-alias-match-guard`）

- **契約**：`terms_in` 注入匹配時，alias 鍵若歸一化後 ∈ 人称代詞併集（zh/ja/en 三表，
  `store.py:_ALIAS_PRONOUN_STOPLIST`，與 `is_speech_marker` 同一 `_match_text` 歸一）
  或長度 == 1（單字），不參與命中。source 本體鍵永不剔除；`provisional` 跳過、
  `_SOURCE_ONLY_TYPES` 行為不變。
- **依據**：2026-10-23 run 實證，dump 行 83.4% 靠 alias-only 命中，主觸發為舊庫污染
  aliases（`我` x125 等代詞/單字）；主上定案不遷移舊庫，故在匹配面擋。預測砍
  alias-only 的 27%（dump 全體 ~23%）。
- **邊界**：只動 `terms_in` 內部過濾；`term_match_sources` 本體不動（review evidence +
  recurring 共用）。併集不按 src 分流（三表字符集幾無交集；現庫誤傷面為零，見任務
  research/alias-only-breakdown.md）；殘餘多字跨 term 別名（依彤/肉棒類）另案。
- **驗收**：回放一章，dump 行 alias-only 佔比降且無既有條目重複提案率上升；升則 stop
  rule（縮為 extractor 單路徑或 revert）。

## 21. 約束分級 `binding_of`：專名硬錨 / 描述性語義錨（2026-10-28，task `10-28-glossary-binding-tier`）

- **契約**：type→約束等級的唯一映射為 `store.py:TERM_TYPE_RIGID_SET` + `binding_of()`
  （緊鄰 `TERM_TYPE_PRIMARY_ORDER`；10 型 rigid：PERSON/GPE/ORG/LOCATION/FAC/LOC/
  WORK_OF_ART/EVENT/NORP/SETTING，其餘＋legacy＋未知值一律 anchor）。binding **純派生、
  不落 DB 欄**；prompt 或他模組禁止再寫第二份 rigid 清單（1.8.4.1 延伸）。
- **依據**：主庫實測硬實體 type 僅 22.7%，描述性（含 subtype=onomatopoeia 21.1%）被
  `TARGET_ZH_TW_RULE` 全表硬鎖；note「全書須保持一致」樣板 provenance=auto 為抽取端產出
  （那些年庫 75.2%），非 review 寫入（review_workflow 零 note 寫入、rounds 檔內為注入回聲）。
- **邊界**：PRODUCT/ITEM/TITLE 刻意不入 rigid（通名混入实证：`短裙|PRODUCT|全書須一致`；
  TITLE 依 arbiter 先例准許稱謂隨場景）。存量 note 不清洗，仍照舊注入；ingestion 剝離閘
  與 QA 軟條目豁免為後續任務。`GLOSSARY_MERGE_SYSTEM` 的「统一理由」是合併裁決理由
  （關聯資訊），非本條禁令對象。
- **驗收**：`test_binding_of_rigid_and_anchor_split`、`test_render_glossary_binding_sections`
  綠；渲染混合集 rigid 段在前（見 prompts-conventions §26）。

## 22. note 樣板剝離閘：`strip_note_boilerplate`（2026-10-28，task `10-28-note-boilerplate-ingest-gate`）

- **契約**：note 欄位的「譯法一致性約束」（全書統一／須一致／與對照表一致…）與
  「批內 provenance 噪聲」（本批確認／本章出現／譯為…）由 `store.py:strip_note_boilerplate`
  剝離。**全倉唯一 pattern SSOT**（`_NOTE_*` 常數群同址、模組層預編譯）；任何模組
  不得持有第二份樣板清單（prompts 只呼叫函數）。
- **演算法＝子句級**（2026-10-28 修訂）：切句（`。！？；\n.`）→ 切子句（`，,`，**括註
  深度感知**：`（）`/`()` 內的切分符不切）→ 只丟命中子句 → 一句全命中才丟整句 →
  有移除時 `rstrip("；;，,、")`。冪等、純函數、全命中回空字串。
- **硬排除**：含 `原語:` 的子句不剝離（`validate_term_claim` 的 FOREIGN_LANG 閘依賴
  它）；含 `理由` 的子句不剝離（`merge.py` 的合併裁決理由屬關聯資訊）。
- **套用點**：`validate_term_input`（`origin != "manual"`）＋ `upsert_term`
  （`manual=False`）。`manual=True`／`origin="manual"` **完全豁免**——人工顯式意圖
  不改寫；豁免安全的前提是渲染端遮蔽（§26 prompts-conventions）為 backstop。
  合併路徑 `retire_term`/`absorb` 的 `note_append` 不經此閘。
- **依據（全庫實測，唯讀 SELECT）**：句級會把整條 note 清空——主庫 69/1088（6.3%）、
  那些年 689/4058（17.0%），實例 `泉鏡花`（「日本作家（1873-1903）」）、`コメンテーター`
  （純語義句被 P2 誤殺）。子句級降至 13（1.2%）／0（0.0%）；殘留「一致/統一」由
  2.2%／8.9% 降至 0.0%／0.3%（擴充 `須` 與 P1d 對照表規則後）。
- **邊界**：**僅 note 欄位**（source/target/aliases/extra/reading 不動）；本函數是全倉
  唯一允許丟棄 LLM 輸出的內容閘（llm-output-preservation 的 glossary 許可例外），
  不得擴大成通用截斷。不清洗 DB、不新增事件通道。
- **已知殘留（不阻斷，勿再擴 pattern 硬清零）**：① `げっ`/`ぐぇっ` 類——括註內
  `本章出現 N 次` 觸發 P2，語義子句隨之消失（2 條）；② `タンマ` 類——`！` 在 `「」` 內
  被當句界，P2 跨句漏命中；③ `同批` 不在 P2 scope（`本批` 才是）；④ `存在衝突`
  刻意不剝離（是資訊，不是樣板）。
- **驗收**：`tests/test_glossary.py::TestNoteBoilerplateStrip`（真實樣本回歸：七條
  句級誤殺案例、`須`/對照表、括註感知、冪等 7 樣本、語義反例 `纯欲`「矛盾統一」）。
