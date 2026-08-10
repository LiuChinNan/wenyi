# Glossary Guidelines

> 術語庫（glossary.db）契約與 R-18 源文錨定設計決策。

---

## Overview

術語庫是**已核准譯法的 SSOT（single source of truth）**，不是模型輸出的垃圾桶。本檔記錄三件事：

1. **`GlossaryStore.validate_term_input` 的完整可執行契約**（所有 writer 的統一入庫防禦）
2. **Oracle 駁回的範圍**（`SourceAnalysisRecord` 正式 record 等——未來 AI 不得重新引入）
3. **R-18 源文錨定意圖**（glossary 為何必須源文錨定、不能譯文軟化）

心智模型（handoff 0811_0133 §7）：

```text
源文可觀測事實             翻譯中觀測到的映射              已核准全書譯法
NLP token / POS / NER  ->  extractor LLM candidate  ->  glossary.db SSOT
```

- `GlossaryTerm`（store.py:40-65）：`source`(PK)/`target`/`reading`/`type`/`gender`/`aliases`/`first_chapter`/`note`/`status`。`source` 是 storage identity（raw PK）。
- 信心框架：種子/人工 resolve/Review 糾正 ＞ 抽取快照；recurrence≥2 高信心；軟化 target（肉棒→勃挺）低信心。
- **R-18 動機**：extractor 以「實際譯文」為 target 快照，被軟化就凍壞 → `prepare --nlp` 讓它看源文錨定（見 §5）。

---

## 1. `validate_term_input` 契約（7-section 模板）

> 本節是強制契約。任何改動必須維持下列行為；改動前先讀完 §1.4 的錯誤碼矩陣與 §1.6 的測試要求。

### 1.1 Scope / Trigger

- **範圍**：所有準備寫入 glossary.db 的 `GlossaryTerm` 的集中入庫前防禦。所有 writer（extractor / refiner）**必須**先過此函式再進 `upsert_term`。
- **觸發**：`extractor.extract_and_store`（extractor.py:304）與 `refiner.apply`（refiner.py:89）兩個呼叫點。**禁止**繞過它直接 `upsert_term` 模型輸出。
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

## 2. 呼叫點與失敗語義

| 呼叫點 | 傳參 | 失敗處理 | 理由 |
|---|---|---|---|
| `extractor.extract_and_store`（extractor.py:304） | `source_text=source_text, origin="extractor"` | `except ValueError: continue`（extractor.py:305-306）——**跳過該 term，不 abort** | 自動化批次：單一 term 不合法不應中斷整章抽取 |
| `refiner.apply`（refiner.py:89） | `origin="refiner"`（無 source_text） | 不捕獲，`ValueError` 向上傳出 `glossary_refine`（cli.py:880 呼叫點無 except，僅 `finally: glossary.close()`，cli.py:887-888），由 Typer 預設處理 → exit 1 | 互動命令（人工在 loop）：資料格式錯誤應明確失敗 |

- extractor 的 target 出現性驗證在**更早**的 deterministic gate（extractor.py:149-154）：`source_matches_text(source, source_text)` 與 `source_matches_text(target, target_text)` 任一不命中 → `continue`。這是 P1-5 的落地，**只驗證出現性（occurrence），不驗證映射正確性（mapping）**——固定 seed/人工 resolve 才是權威 mapping 來源（oracle §2 row 7）。
- refiner 的 `research()` 另有一道身份守衛（refiner.py:61-63）：模型回傳的 `source` 必須等於 CLI 指定的 term（source 是 glossary PK，模型不得藉輸出換掉），否則回 `None`。

---

## 3. Oracle 駁回範圍（禁止模式）

> 來源：oracle 高階審查（research/oracle_high_end_review.md §2 row 4、§3.3）、prd.md Rejected Findings A-framework、handoff 0811_0133 §3。**未來 AI 不得在本任務範圍重新引入。**

**駁回：完整 `SourceAnalysisRecord`**（schema_version / source_digest / 正式 record / 單一 evidence renderer）：

- oracle 曾建議建立正式 persisted contract（含 `schema_version`、`source_digest`、`language`、`analyzer_id`、segments、aggregate，讀取必先驗 identity）——**被資深工程師駁回為過大**。
- 其重部件正是 3 個新任務的基礎：`08-10-nlp-config-params`（config-driven model selection）、`08-10-r18-resume-nlp`（digest/stale policy）、`08-10-nlp-sentence-split`（sentence boundary）。
- **本任務只做最小 DRY**：`Orchestrator._load_nlp_aggregate(store, chapter)`（orchestrator.py:368-373）合併兩處 `(store.load_nlp_chapter(...) or {}).get("aggregate")` 解包，使用點 orchestrator.py:1545 與 :1610。此 helper 是**已接受的**最小 DRY；oracle 建議的 `load_source_evidence`（讀取+schema 驗證+identity 驗證+budget+render）是**被駁回的**過度範圍，屬 `r18-resume-nlp`。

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
- **P1-3 穩定錯誤碼**：`error_record(error) -> {"code": str(reason or type), "error_type": type}`（trans_novel/errors.py）；raw `str(error)`/`repr(error)` 不再落盤（orchestrator.py:2570-2584）。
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

## Common Mistakes

- **繞過 `validate_term_input` 直接 `upsert_term` 模型輸出**：所有 writer 必須先驗證。glossary 是 SSOT，不可讓 metadata 成為無界模型垃圾桶（oracle §2 row 6）。
- **把 extractor alias 規則「簡化」回字面 source-only 匹配**：會殺掉敬稱 alias（堀北さん），見 §1.7。
- **重新引入 `SourceAnalysisRecord` 或正式 record class**：已駁回，屬 `r18-resume-nlp`，見 §3。
- **假設 `validate_term_input` 驗證 target 出現性**：`target_text` 參數目前未使用；target 出現性由 extractor.py:151-154 的 deterministic gate 負責。
- **把 extractor 的 invalid term 當成 abort**：extractor 呼叫點是 `continue` 跳過（自動化批次不中斷）；refiner 呼叫點才讓 `ValueError` 上拋（互動命令明確失敗）。
- **動 prompts.py:165/:430 的 `$candidates_json`**：那是 glossary_history 模板，與已刪除的 `RefineSuggestion.candidates` 無關。
- **宣稱 occurrence gate 是 mapping validation**：它只驗證出現性，不驗證映射正確性（oracle §2 row 7）。