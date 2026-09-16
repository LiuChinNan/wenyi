# Canonical De-Alias & Majority-Vote Merge 契約

> 2026-08-22 落地（task `08-21-canonical-dealias-majority-vote`）。逐章證據歸併回
> book-scope bible 前，先 **canonical de-alias**（多源名字歸一，canonical.json SSOT），
> 再 **MAJOR VOTING**（全字段逐 key 計票 + LLM 自由裁決）合成 rich 條目。canonical
> 統一實體身份，作用於 `analysis.json`（bible 展示 + known_context）與 `glossary.db`
> （合併條目 + aliases 同步 + conflict）。LLM auto 全流程（個人工具），盡量正確下
> 減少 LLM 開銷；僅主上喜歡的書才手動 review。

## 1. Scope / Trigger

- 觸發：`prepare` 逐章證據管線終局歸併（`_finalize_bible`）與逐章增量歸併
  （`_incremental_reconcile`）——證據先經 canonical 映射 de-alias 歸一，digest
  按 canonical source 計，再逐 canonical 角色/術語 vote-merge。
- 核心不變量：**digest 命中 → 逐位元不變、零 LLM**；manual 覆蓋永遠贏；
  被併入 glossary 行保留（terms_in 按 source+aliases 匹配，刪行丟正文命中）。
- 真實書實證：25 條角色 → gold 5 簇；與野 8 章 5 target / 柊木さん 6 章 4 target
  / 龍田川 2 章 gender {男,女}——跨章衝突投票收斂有真實價值。

## 2. Signatures

```python
# trans_novel/agents/analyzer.py
def canonicalize_sources(
    sampling_chars: dict, sampling_terms: dict,
    char_sources: list[str], term_sources: list[str],
    glossary_aliases: dict, existing: dict,
    book_brief: str = "", drop_speech_marks: bool = False,
) -> dict | None
    """LLM canonical 归一提案（strong）。失败回退 None（调用方标 retryable）。"""

def vote_merge_character(
    source: str, sampling_entry: dict, chapter_evidence: list[dict],
    aliases: list[str], book_brief: str = "",
) -> tuple[dict, list[dict]]   # (merged_entry, conflicts)
    """逐角色 MAJOR VOTING（strong，逐角色 1 次）。失败回退抽样 entry + 确定性投票结果。"""

def vote_merge_term(
    source: str, sampling_entry: dict, term_evidence: list[dict],
    aliases: list[str], book_brief: str = "",
) -> tuple[dict, list[dict]]   # (merged, conflicts)

# 纯函数（模块级）
def _count_votes(entries: list[dict]) -> dict          # per-key-per-value，嵌套字段逐叶键
def _resolve_votes(base: dict, entries: list[dict]) -> tuple[dict, list[str], dict]
    # 裁决链：多数 → 抽样 tie-break → unresolved（交 LLM 自由裁决）

# trans_novel/pipeline/orchestrator.py
def _reconcile_bible(self, store, analysis: dict, book_brief: str) -> tuple[dict, int]
def _reduce_terms_v2(
    sampling_terms, term_evidence, term_canon_map, term_aliases, book_brief,
    stored_digests: dict | None = None, existing_terms: list[dict] | None = None,
) -> tuple[list[dict], dict[str, str], int]   # (merged_terms, per-canonical terms_digest, merged_count)
def _build_canonical_maps(canonical: dict | None) -> tuple[dict, dict, dict, dict]
    # 纯函数：(char_canon_map, char_aliases, term_canon_map, term_aliases)
def _sync_glossary_aliases(
    store, canonical: dict | None, new_terms: list[dict] | None = None,
    *, drop_speech_marks: bool = False,
) -> None

# trans_novel/pipeline/runstore.py
def load_canonical(self) -> dict | None   # state/<book>/canonical.json
def save_canonical(self, data: dict) -> None   # write_json_atomic

# CLI（trans_novel/cli.py）
trans-novel canonical list <input>        # 映射/conflict 表格
trans-novel canonical edit <input> <source> --canonical <C> [--alias <a>]... [--type character|term|auto]

# config（trans_novel/config.py）
canonical.drop_speech_marks: bool = False   # R6 口癖/敬語開關（長篇）
```

## 3. Contracts

### 3.1 canonical.json（SSOT，可版本控制）

```json
{
  "version": 1,
  "characters": {"波多江秀一": {"aliases": ["波多江", "俺", "秀一"], "manual": false}},
  "terms": {"全裸": {"aliases": ["全裸生活", "すっぽんぽん", "裸"]}},
  "conflicts": [
    {"canonical": "波多江秀一", "key": "gender", "values": {"男": 3, "女": 1},
     "resolved": "男", "reason": "多数"}
  ]
}
```

- `manual:true` 條目 LLM 永不覆寫（canonicalize 合併時跳過）。
- 失敗標 `retryable:true`（該 source 自為 canonical），不寫 accepted，重跑收斂。
- **F1**：`conflicts` 為合併非覆寫——只移除 `needs_merge` 角色的舊 conflict 再併
  本輪；術語變更不得清空歷史角色 conflict。

### 3.2 canonicalize gating（`_reconcile_bible`）

- 觸發：canonical.json 缺失 / 有未映射 source / 有 `retryable` 條目。
- 首輪傳全部 source；重跑只傳 `unmapped + retryable`（既有條目保留）。
- manual 條目不覆寫；既有 non-manual 條目 aliases 用**並集**擴展（不丟舊別名）。

### 3.3 digest 門控（R3，零 LLM 重跑）

- digest 輸入 = 抽樣 entry + 簇內全部章證據 + `{"__aliases__": sorted(aliases)}`
  ——**aliases 進 digest**：手動 edit canonical.json（alias 變）→ digest 變 →
  受影響角色重 merge。
- `characters_digest` = `{canon: hash}`；`terms_digest` = `{canon: hash}`（per-canonical
  dict，非單一字串）。
- **`_reduce_terms_v2` digest 命中必須復用既有 merged 條目（不重投，零 LLM）**——
  傳入 `stored_digests` + `existing_terms`；命中 → `merged[canon] = entry; continue`。

### 3.4 MAJOR VOTING（R2，全字段）

- 逐 key 逐值計票（per-key-per-value），嵌套字段逐葉鍵（illustrate_reference 12 鍵
  / sexual_desire 5 鍵）。
- 裁決鏈：多數 → 抽樣 tie-break（抽樣僅作 tie-break 權威，不作普通一票）→
  自由裁決（LLM 綜合 rich 字段）+ 記 conflict。
- 身份字段（target/reading/gender）投票結果權威；rich 字段 LLM 有值優先。
- 失敗回退抽樣 entry（零中斷）。

### 3.5 glossary 同步（R5 + F2）

- **F2 時序**：`_reconcile_bible` 內**不**同步；唯一 checkpoint =
  `seed_glossary(final=True)` 之後（主流程 orchestrator.py:1251 後）——
  seed 後 canonical 主列齊全再補 aliases ∪。
- 被併入行保留（不刪）；獨立譯法行（柊木さん→柊木小姐）保留；
  既有 target 不覆寫（sacrosanct）；target 衝突記 term_conflicts。

### 3.6 R6 口癖/敬語開關（`canonical.drop_speech_marks`，2026-08-22 主上裁示）

- 開啟（長篇家族）：口癖/敬語——代名詞（俺/僕/私/君/お前 等）+ 敬語後綴
  （さん/くん/ちゃん/君/様/殿/先生，含 人名+敬語 如 波多江くん）——
  **不得獨立成 canonical 主條目**（prompt 規則注入）、不同步為 glossary 獨立行
  （`_sync_glossary_aliases` 過濾 `is_speech_mark`——09-05-speech-marker-ssot
  起 SSOT 在 `glossary/store.py`，understanding 只 import）；僅可作人名 alias（需同章
  共現語境證據）。
- 關閉（小品 R-18，預設）：俺 等 1-vs-1 解消照舊。**不刪既有 alias**。
- 語意限制：alias 歸一僅限「主條目用該自稱」的語境事實——不可反推
  「用俺自稱的波多江君 = 波多江秀一」（長篇多人共用俺）。

## 4. Validation & Error Matrix

| 條件 | 行為 |
|---|---|
| canonicalize LLM 失敗 | source 自為 canonical + 標 retryable，不寫 accepted，零中斷 |
| canonicalize 空/不完整提案 | 未映射 source 自為 canonical（重跑會再觸發 gating） |
| manual 條目 vs LLM 提案 | manual 贏，LLM 不寫 |
| canonical.json alias 變（手動 edit） | digest 變 → 受影響角色重 merge |
| 證據不變 + canonical 不變 | digest 命中，零 LLM、逐位元不變（`bible_merge_skipped`） |
| 術語變更、角色 digest 全命中 | F1：既有角色 conflict 保留（合併非覆寫） |
| vote LLM 失敗 | 回退抽樣 entry + 確定性投票結果 |
| glossary 既有 target | 不覆寫（append-only aliases + term_conflicts） |
| drop_speech_marks=True + 主條目命中口癖/敬語 | 不同步為獨立行（既有行保留） |
| CLI `--type` 非 character/term/auto | `typer.BadParameter` → exit 2（F3） |

## 5. Good / Base / Bad Cases

- **Good**：小品 R-18，俺→波多江秀一 1-vs-1 解消；逐章增量後下一章 known_context
  讀到規範名 + 別名；digest 命中重跑零 LLM。
- **Good**：drop_speech_marks 開啟時長篇家族——俺/波多江くん 不獨立成條目，
  波多江秀一 正常收 aliases。
- **Base**：證據不變重跑 → `merged_count == 0`，analysis.json 逐位元不變。
- **Bad**：把口癖/敬語當獨立 canonical 主條目（長篇會 target 衝突爆炸）；
  術語變更清空角色 conflict（F1 已修）；`_reduce_terms_v2` 每次重投（零 LLM
  破壞，已修）。

## 6. Tests Required（斷言點）

`tests/test_canonical_vote.py`（44 測試，2026-08-22）+ `tests/test_chapter_bible_reconcile.py`：

- canonical.json round-trip / load 缺失 None。
- `_count_votes`：標量 + 嵌套葉鍵 + 「不明」/空值不計票。
- `_resolve_votes` 三分支：多數 / 抽樣 tie-break / unresolved（交 LLM 自由裁決）。
- canonicalize：提案 shape / 失敗 None / prompt 規則注入（drop_speech_marks on/off）。
- vote_merge_character/term：身份字段投票權威 / rich 字段 LLM 優先 / 失敗回退。
- `_reconcile_bible`：gating（未映射 → 1 次 canonicalize，全映射 → 0 次）/
  digest 穩定重跑逐位元不變 / manual edit 觸發重 merge / gold fixture 25→5 簇 /
  F1 conflicts 保留。
- `_reduce_terms_v2`：多章投票 / 單章收編 / per-canonical digest / digest 命中零重投。
- `_sync_glossary_aliases`：被併入行保留 / aliases ∪ / 獨立譯法保留 / term_conflicts /
  R6 過濾（開/關）。
- CLI：list 表格 + conflicts / edit manual:true + source 搬移 / 非法 `--type` exit 2。

## 7. Wrong vs Correct

#### Wrong（已修，測試釘住）
```python
# ① _reduce_terms_v2 每次呼叫都對多章術語重投（LLM）——早退只擋 save 不擋 LLM
def _reduce_terms_v2(...):
    for canon in ...:
        if multi_chapter: entry = vote_merge_term(...)   # 每次重投，破壞零 LLM

# ② canonical["conflicts"] = all_conflicts  # 無條件覆寫，術語變更清空角色 conflict

# ③ _reconcile_bible 內 _sync_glossary_aliases(...)  # seed 前主列未建，同步為空操作
```

#### Correct（現行）
```python
# ① digest 命中復用既有 merged 條目（傳 stored_digests + existing_terms）
if prev == digest and existing_terms:
    merged[canon] = next((t for t in existing_terms if t.get("source") == canon), None)
    continue

# ② conflicts 合併：只移除 needs_merge 角色的舊 conflict
old = [c for c in old_conflicts if c.get("canonical") not in needs_merge]
canonical["conflicts"] = old + all_conflicts

# ③ 唯一 sync checkpoint = seed_glossary(final=True) 之後
self._sync_glossary_aliases(store, store.load_canonical(), analysis.get("terms"), ...)
```

## Common Mistake

> **Warning**: 不要在 `_reduce_terms_v2` 內無 digest 門控直接重投多章術語——早退
> （`bible_merge_skipped`）只擋 save，不擋 LLM 呼叫；必須傳 `stored_digests` +
> `existing_terms` 讓命中路徑復用既有條目。
>
> **Warning**: `_sync_glossary_aliases` 的 maps 參數（char_canon_map/term_canon_map）
> 是死參數（body 只迭代 canonical dict）——2026-08-22 已從簽名移除；勿重新引入。
>
> **Warning**: 口癖/敬語（俺/君/ちゃん）在長篇小說不可當獨立 canonical 主條目或
> 可靠 alias——只能說「主條目用該自稱」，不能反推「用該自稱者 = 主條目」。
> 小品書（人物少）1-vs-1 可用，靠 `canonical.drop_speech_marks` 開關切換。

## 8. analysis.json 角色身份 SSOT（2026-09-16 遷移，task 09-16-analysis-json-ssot）

> 角色身份（master 名 / aliases / manual / retryable / conflicts / 完整記錄）
> 以 `analysis.json["characters"]` 為唯一權威來源；`canonical.json` 降為遷移輸入
> 與相容投影，不再作為角色身份權威。術語 canonical 行為不變（`_reduce_terms_v2`、
> `term_conflicts`、術語 glossary 同步照舊）。

### 8.1 新 helper 模組 `trans_novel/pipeline/character_identity.py`

純函數層（不直接持久化，持久化邊界仍是 `RunStore.save_analysis`）：

```python
normalize_character_aliases(record) -> record   # R4：去 self-alias / 空串 / 重複 / 控制字元
load_character_index(analysis) -> dict[str, dict]   # source→record 索引
find_character_master(analysis, source_or_alias) -> str | None
upsert_character_master(analysis, source, fields, *, manual=True) -> analysis
attach_character_alias(analysis, alias, master, fields=None, *, manual=True) -> analysis
merge_character_identity(analysis, evidence, aliases=None, *, manual=False) -> analysis   # R9 欄位級合併
migrate_canonical_characters(analysis, canonical) -> analysis   # R7 舊 canonical 遷移
```

**旗標與歸屬不變量（R11）**：

- `manual=True` 永遠贏；`manual=False` 只能作為缺省值，**不得把既有
  `manual:true` 記錄降級**。`upsert_character_master` 與 `merge_character_identity`
  均遵守此語意。
- `attach_character_alias(analysis, alias, alias)` 表示「該 alias 脫離舊 master，
  升為自身 master」；實作必須先從所有舊 master `aliases` 移除該值，再建立/更新
  同名 master，避免同一字串同時是別人的 alias 又是 master（raw→canonical map
  會因迭代順序漂移）。

### 8.2 nlp-fix 角色路徑（`review_loop.py`）

- PERSON/CHARACTER 的 `--canonical` / `--alias-to` 走 `character_identity` → 寫
  `analysis.json`，不寫 `canonical.json`。
- `--alias-to` 嚴格閘（R3）：master 必須已在 `analysis.json` 註冊，否則 `ValueError`。
- 自 alias bug（R4）：`build_canonical_update` 排除 `source == canonical_name` 的 self-alias。

### 8.3 understanding 歸併遷移（`understanding.py`）

- `_build_canonical_maps(canonical, analysis)`：角色 canonical maps 改由
  `analysis.json["characters"]` 的 source + aliases 建。
- 角色 conflict 從 `canonical.json["conflicts"]` 遷移進 `analysis["character_conflicts"]`
  （一次性遷移，保留歷史）。
- `new_chars` 迭代 master（`all_char_canons`），過濾無 `source` 的記錄（`vote_merge_character`
  無證據早退回傳空 base 的 `{}`）。
- `first_run` 改查 `analysis.json` 角色（非 `canonical.json`）。
- digest 不變量保留：證據 + aliases 不變 → 零 LLM、`analysis.json` 逐位元不變。

### 8.4 候選匯出遷移（`glossary/export.py`）

- 角色候選（master + aliases）改由 `analysis.json["characters"]` 提供
  （`_collect_from_analysis_characters`）；`canonical.json` 僅保留術語候選
  （`_collect_from_canonical` 只處理 `terms`）。

### 8.5 新增 `character` CLI 子命令（`cli.py`）

```
trans-novel character list <input>          # 列 master / aliases / manual / pragmatics
trans-novel character edit <input> <source> --master <name> [--alias <a>]...
trans-novel character merge <input> [--chapters 2,3]   # 重跑角色/術語終局歸併（reduce）
trans-novel character rebuild <input> [--chapters 2,3] # 重跑 + 寫 legacy canonical.json.characters 投影
```

- `character` 加入 `_API_CHECK_EXEMPT_COMMANDS`（list/edit 不需 provider key；
  merge/rebuild 跑 LLM reduce 時才需 key）。
- `merge`/`rebuild` 走 `Orchestrator.run_understanding(extract=False, dialog=False, reduce=True)`。
- `rebuild` 額外寫 `canonical.json["characters"]` 派生投影（遷移期相容，非權威）。

### 8.6 測試

- `tests/test_character_identity.py`：helper 純函數（25 測試，含 H1 MOVE）。
- `tests/test_nlp_fix_canonical.py`：nlp-fix 角色路徑（24 測試）。
- `tests/test_character_cli.py`：`character list/edit` CLI（2 測試）+ merge/rebuild（3 測試：reduce 開關、legacy 投影）。
- `tests/test_canonical_vote.py` / `test_evidence_merge.py` / `test_glossary_review_loop.py`：
  角色 canonical 相關斷言改打 `analysis.json`。

## 關聯

- `chapter-bible-reconcile.md`：`_reconcile_bible` digest 門控骨架（本檔是它的
  canonical + 投票進化——`merge_character_bible` 已由 `vote_merge_character` 取代）。
- `glossary-guidelines.md` §7：prepare 逐章證據管線 + provenance（同源 digest 概念）。
- `llm-output-preservation.md`：歸併層不丟 LLM 輸出（digest 命中復用是節省不是丟棄）。
