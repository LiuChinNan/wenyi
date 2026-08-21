# LLM 輸出保護原則（禁止因長度丟棄）

> 2026-08-21 主上定案：LLM 呼叫昂貴，其產出**除 glossary SSOT 鍵外，不得因長度被丟棄或截斷**。

## 原則
- **除 `trans_novel/glossary/store.py` 外，任何模組不得因欄位/輸出長度丟棄 LLM 回傳資料。**
- glossary 的 `_MAX_TERM_LEN=64` 僅約束 `source`/`target` 這兩個 SSOT 鍵
  （`store.py:296-307`），是**許可的例外**。
- 證據/分析層（`analyzer.normalize_chapter_evidence`）只守三閘：
  ① `source` 字面命中章源文（防捏造實體）② 控制字符（防注入）
  ③ schema 白名單（防越權欄位）。**不對描述性欄位
  （`note`/`age`/`sexual_*`/`style_note`）設長度上限**。

## 實際案例（2026-08-21 修復）
- 舊行為：`analyzer._valid_claim` 對**所有標量欄位**套 `_MAX_TERM_LEN=64`
  （copy 自 glossary 的 SSOT 鍵約束），任一欄位超長即丟整條角色 →
  逐章角色分析 21 章中 19 章 `characters` 全空。
- 證據：`events.jsonl` 顯示 21 次逐章 LLM 呼叫全部 `finish_reason=stop`、
  零截斷、19/21 實際回傳含 `characters` 的有效 JSON——資料係被准入闸丟棄，非 LLM 失敗。
- 修復：移除 `analyzer.py` 長度閘（`_valid_claim` ~:75 / `style_note` ~:180），
  僅留 source 命中 + 控制字符 + schema 白名單。
- 書級 `analyze()` 本就無此閘 → 這也是「書級成功、逐章失敗」錯覺的根因。

## 禁止模式（Forbidden Pattern）

### Don't: 因長度丟棄 LLM 輸出欄位

**問題**：`analyzer._valid_claim` 把 glossary 的 SSOT 鍵長度約束（`_MAX_TERM_LEN=64`）誤用到所有標量欄位。

**錯誤（舊 code，已移除）**：
```python
# analyzer.py（舊）
_MAX_TERM_LEN = 64  # copy 自 glossary

def _valid_claim(claim):
    for field in ("source", "target", "note", "age",
                  "sexual_attraction", "style_note", ...):
        if field in claim and len(str(claim[field])) > _MAX_TERM_LEN:
            return False  # 超長即丟整條角色
```

**為何錯**：`note`/`age`/`sexual_*`/`style_note` 是 LLM 自由產出的描述性欄位，長度無上限；一欄超長就整條角色消失，導致逐章分析 21 章中 19 章全空。LLM 呼叫昂貴，丟棄即浪費。

**正確（現行）**：
```python
# analyzer.py（現行）— 只守三閘，不設長度上限
def _valid_claim(claim):
    # ① source 字面命中章源文（防捏造）
    # ② 控制字符（防注入）
    # ③ schema 白名單（防越權欄位）
    ...
```

**替代方案**：需約束長度時，只在 glossary store 的 SSOT 鍵層（`store.py:296-307`）做；證據/分析層保留完整 LLM 輸出。

### Common Mistake: 把 glossary 的 `_MAX_TERM_LEN` 複製到別處
- **症狀**：某 LLM 輸出欄位被「超長即清空/丟棄」。
- **成因**：以為 glossary 的長度上限是通用慣例。
- **預防**：glossary 長度上限**只**約束 `source`/`target` 這兩個 SSOT 鍵；其餘 LLM 輸出一律不設長度上限。

## 全仓掃描結論（2026-08-21 audit）
- **必修**：`analyzer.py:75`、`analyzer.py:180`。
- **許可例外**：`glossary/store.py:296-307`。
- **其餘長度判斷**皆為「截斷餵給 LLM 的 INPUT」（`source[:8000]` 等）或
  「不丟資料的校驗」（`OutputTruncationError` 前置攔截等），**不在此限**——
  改它們反而增 token 成本，與「LLM 貴」自相矛盾。
- `review_loop.py:470-471` 為**計數**上限（非長度），防 review 爆炸，另行標注不擅改。

## 伴生修復：source 字面約束（2026-08-21，次因）

長度閘移除後，逐章仍有部分章節角色被反捏造閘（source 字面命中）丟棄。實證（`events.jsonl` 原始輸出 + `source_matches_text` 復算）發現被丟 source 有兩類非字面形式：

- **括號型** `柊木（さん）`、`波多江（俺）`：核心名在章文，但括號說明使其不命中。
- **斜槓型** `波多江／俺`、`柊木さん／静音`、`秀一 / 俺`：模型用 `／`/`/` 拼接自稱/別稱，組合式不命中。
- 另有純描述標籤 `OL女性`、`見知らぬ女性／美人の女の人` 屬真幻想（章文無此字面 token），閘丟棄為正確反捏造。

修復：`prompts.py` 收緊 source 約束（書級+逐章共用的 `_ANALYZER_ENTITY_FIELDS` schema 描述 + 逐章 `ANALYZER_CHAPTER_SYSTEM` 反幻想句 + 逐章 `ANALYZER_CHAPTER_USER` 的 known_context 框定），
明定 source = 章文【單一】字面 token，禁括號/斜槓/空格拼接別稱/自稱/描述，禁止補風捉影。
閘本身不鬆動（反捏造仍生效）；靠模型輸出規範 source 合法過閘。
真幻想型（章文確無字面 token）仍會被閘丟棄——此為預期反捏造行為，非 bug。

## 約定：source 必須是章文單一字面 token

**What**：`characters[].source` 必須嚴格等於該角色在章文中出現的原文 token（含敬稱/讀音原形），不得用括號、斜槓（`／`/`/`）、空格拼接別稱/自稱/描述。

**Why**：反捏造閘 `source_matches_text` 要求 source 字面命中章文；非字面形式（`波多江（俺）`、`波多江／俺`）會被丟，造成角色「明明在文裡卻分析不到」。

**Bad（模型易犯）**：`波多江（俺）` · `波多江／俺` · `波多江 / 俺` · `OL女性`（描述標籤）
**Good**：`波多江` · `柊木さん` · `与野莉々子`

**Prompt 約束位置**：`prompts.py` 的 `_ANALYZER_ENTITY_FIELDS`（書級+逐章共用 schema 描述）、`ANALYZER_CHAPTER_SYSTEM` 反幻想句、`ANALYZER_CHAPTER_USER` 的 known_context 框定。

## 反捏造閘驗收矩陣（source_matches_text）

| 情況 | 結果 |
|------|------|
| source 字面在章文（如 `柊木`） | 保留 |
| source 含括號/斜槓拼接（如 `波多江（俺）`、`波多江／俺`） | 丟（預期，模型應輸出規範 source） |
| 章文無此字面 token（真幻想，如 `OL女性`） | 丟（預期反捏造） |
| 控制字符 / 越權欄位 | 丟 |

> **Gotcha**：閘是正確的反捏造機制，不要為「救回」被丟角色而鬆動閘；正解是讓 prompt 產出字面 source（見上「約定」）。
