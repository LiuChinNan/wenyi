# Design：語言對規則引擎 + 人機分工（v2，取代 salvage 淨化）

> v2 修訂：salvage 拆段已死。核心模型改為
> `LLM claim → prompt/schema 降違規 → store 驗證不變式 → 寫原始合法值或拒收`（oracle 對抗審查確認）。

## 核心決策

**1. 不變式 per-pair 資料化（Q1=A）**

```python
# store.py（或獨立 rules.py）
@dataclass(frozen=True)
class LanguagePairRules:
    pair: str                      # "ja->zh-TW"
    forbidden_scripts: tuple[str, ...]   # regex 字元類，如 r"[ぁ-んァ-ヶ]"
    forbidden_chars: tuple[str, ...]     # 如 ("々",)
    annotation_regexes: tuple[str, ...]  # 括註含禁語言的形態
    note: str = ""

LANGUAGE_PAIR_RULES: dict[str, LanguagePairRules] = {
    "ja->zh-TW": LanguagePairRules(
        pair="ja->zh-TW",
        forbidden_scripts=(r"[ぁ-んァ-ヶ]",),
        forbidden_chars=("々",),
        annotation_regexes=(r"[（(][^）)]*[ぁ-んァ-ヶ々][^）)]*[)）]",),
    ),
}
```

- `validate_target_for_pair(target: str, rules: LanguagePairRules) -> str | None`
  回傳 None=valid；非 None=rejection reason（機器可讀）。**純 predicate，不回傳替代 target。**
- 空 target → 直接 valid（source-only 條目，跳過 target 規則）。
- 「ー」長音符豁免：`_contains_kana` 刻意不含「ー」的既有語意保留在規則實作中。
- 其他三對（eng/zh-CN→zh-TW、zh-TW→ja）：schema 已支援，日後加 dict entry 即可。

**2. 接線點（取代 `_sanitize_term_target` 的三個呼叫處）**

| 位置 | 現狀 | 改後 |
|---|---|---|
| `store.validate_term_input` | sanitize；None→抛錯 | `validate_target_for_pair`；reason→抛 `invalid_term_target_<reason>` |
| `store.upsert_term` | sanitize；None→"rejected" | 同上；reason→return `"rejected"`（可附 reason 於 log/note） |
| `analyzer.normalize_chapter_evidence` | sanitize；None→skip | 同上；reason→skip 該條 |

- `_sanitize_term_target` 函式刪除（含其測試）；`_contains_kana` 保留供規則實作/測試使用。

**3. source-only 條目（Q2=A）**

- `GlossaryTerm.target` 允許空字串（僅 manual 建立路徑；LLM 生產路徑仍要求非空——extractor/analyzer schema 端既有必填約束不動）。
- 空 target 寫入 → status=`source_only`；之後 `glossary-set`/`glossary-refine` 填入 target 後轉 `ok`。
- `render_glossary`/下游消費點對空 target 條目的行為：仍列出（source 有價值），target 顯示空/佔位。
- DB 不需 migration（target 本就 TEXT 可空值語意；status 是現有欄位新枚舉值）。

**4. CLI：`glossary-set` + `glossary-refine`（Q3=C+A）**

```
glossary-set <epub> <source> <target> [--note ...]   # 手動直接填/改 target，過規則驗證，無 LLM
glossary-refine <epub> <source> [--dry-run]          # LLM 重譯單條目 target
```

- `glossary-set`：upsert 現有條目 target；規則驗證失敗 → 明確報錯不寫。
- `glossary-refine` 流程：讀條目（source/type/note/status）+ 從 state 找該術語出現章節上下文 → 重用 glossary 相關 prompt（translate/refine 語境）→ 新 target → `validate_target_for_pair` → dry-run 顯示舊→新提案；`--apply` 才寫入（refine 後 source_only→ok）。
- 重用既有 glossary prompt 元件（`$term_types`、style brief、規則注入），不另起新 prompt 家族。

**5. reviewer agent 移除（Q4=A）**

- 現狀：`GLOSSARY_REVIEWER_SYSTEM` + cli `_run_glossary_review` 用 LLM 對每條給 keep/noise verdict（+預設 noise）。
- 改後：verdict 全由規則引擎輸出（確定性檢查：target 規則違反 / type 白名單外 / 結構性拒收條件 / source 命中源文）。
  - 規則 pass → verdict=keep；規則 fail → verdict=noise（帶機器可讀原因）。
  - 移除 LLM reviewer 呼叫與其 prompt 使用點；prompt 常數若無其他消費者一併刪除。
- 主上人工複審流程不變：人工白名單（keep=1）無條件保留。

**6. 結構化 prompt 契約（4 生產者）**

- 模板風格統一：guide-word 條列（`【硬規】`/`【格式】`/`【例】`）+ rule 條列 + dirty→clean example + `$variable` 注入。
- 新變數 `$target_rules`：由 `prompts.render()` 從 `LANGUAGE_PAIR_RULES[pair]` 生成人類可讀規則句注入。
- 覆蓋：
  - `GLOSSARY_EXTRACTOR_SYSTEM`（已有硬規，補 `$target_rules` 注入與 example）
  - analyzer entity fields 區塊（prompts.py ~478「建議台灣繁體譯法」→ 硬規 + 例）
  - `VOTE_MERGE_TERM_SYSTEM`（~687-700）
  - `GLOSSARY_HISTORY_SYSTEM` / `GLOSSARY_REFINE_SYSTEM`（~802-834）

## Trade-offs

- reject 會掉 recall（髒 target 條目整條不入庫）。權衡：存「猜測」污染 SSOT 的成本 > 漏收（下次抽取可再捕、或人工 glossary-set 補）。實證存量污染率 7/268≈2.6%，且 refine 提供人工補救路徑。
- reviewer 移除省 LLM 成本；代價是失去「語意品質」自動過濾——由主上人工判斷承接（符合 point 4 哲學）。
- 空 target 合法化擴大 status 枚舉；下游消費點需容忍（逐一盤點 render/consume 處）。

## Rollout / Rollback

- 無 DB schema 變更（status 新枚舉值向後相容；from_row 容忍未知 status）。
- Rollback：revert commit。 LANGUAGE_PAIR_RULES 是純資料，回退不影響舊庫。
