# Canonical De-Alias & Majority-Vote Merge 契約

> 2026-08-22 落地（task `08-21-canonical-dealias-majority-vote`）。逐章證據歸併回
> book-scope bible 前，先 **canonical de-alias**（多源名字歸一，canonical.json SSOT），
> 再 **MAJOR VOTING**（身份/語用欄位逐 key 計票 + rich 欄位高熵候選綜合）合成 rich 條目。canonical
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
bible.term_merge_batch_size: int = 20      # M3 術語批合併批大小（10-20 詞/請求；0=關閉回退單詞路徑，2026-10-22）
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

### 3.4 MAJOR VOTING（R2，身份/語用欄位）+ rich 高熵候選

- 身份/語用欄位逐 key 逐值計票（per-key-per-value）：`gender` + `pragmatics.*`。
- **角色 `target` / `reading` 不走多數投票**（2026-09-17 主上裁示）：名詞/讀音為
  裁決產出非獨立觀測，修正走 `nlp-fix fix` + refine 流程；host 以
  `_resolve_votes(exclude_fields=("target","reading"))` 跳過（不 resolved、不
  unresolved、不 union、不記 conflict），prompt 計票區塊同樣排除。
  術語 `target` / `reading` / `type` **仍走投票**（`_TERM_IDENTITY_FIELDS` 不變）。
- **rich 欄位不進 `_count_votes`**：`human` / `age` / `note` /
  `sexual_excitation_cues` / `sexual_inhibition_cues` /
  `sexual_desire_and_arousal.*` / `illustrate_reference.*` 由 `_rich_candidates`
  收集非未知候選，按 (出現次數 desc, specificity desc, 字串 asc) 排序後交 LLM 高熵綜合。
- 裁決鏈：多數 → 抽樣 tie-break（抽樣僅作 tie-break 權威，不作普通一票）→
  自由裁決 + 記 conflict。
- 身份字段（gender）投票結果權威；pragmatics 子鍵套同一投票鏈並可做
  deterministic union；rich 字段由 LLM 依 `rich_candidates` + 原始章證據綜合，有值優先。
- 失敗回退抽樣 entry（零中斷）。
- **R3 單根物件形狀閘（2026-09-28 POC `09-28-poc-identity-rich-split`）**：`vote_merge_character/term`
  的 LLM 回覆必須是單根物件（含 `source/target` 等欄位），由 `_is_single_root_object(data)` 判定——
  非 dict / 空 dict / 頂層 `characters` 或 `terms` 為 list（如 `{"characters":[...]}`）一律拒收，
  走抽樣 + 確定性投票回退，不寫已處理 digest。成功路徑 host 自寫 `merged["source"] = source`
 （不信任 LLM 回傳 source）。實證：《那些年》411 筆角色回覆頂層皆 `{"characters":[...]}`，
  65 筆內層 source 與請求名不符。
- **R3 source 不符閘 + fallback retryable（同 task follow-up）**：回覆非空 `source` ≠ requested
  canonical → 一律回退（不可覆寫 source 後接納其他欄位）；`fallback_out` list 由呼叫方傳入收集
  fallback canonical——`_reconcile_bible` 對 fallback 角色標 `retryable=True`（manual 不降級）+
  `bible_character_vote_fallback` 事件，digest save 過濾 fallback canon（保留舊 stored digest）；
  `_reduce_terms_v2` 對 fallback 術語 pop 新 digest（`terms_digest` 併回 stored）。效果：fallback
  不推進指紋，未變輸入重跑必重試，成功 vote 後才可指紋命中跳過；每 dirty canonical 每次終局
  至多一次**成功** vote，失敗重試另計。
- **Gotcha（2026-09-28 tre-2 實證，資料丟失級）**：`retryable` 旗標必須同時落 `merged_chars[canon]`——
  `new_chars` 重建以 merged 條目優先，只寫 `upsert_character_master` 的旗標會被靜默丟棄（runtime 實證
  persisted=None），fallback 角色下次不再重試。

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
- `_rich_candidates`：過濾未知/占位值、保留真實章序 `first_chapter` 作 `chapters` refs、
  同章去重、候選排序穩定。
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

# ② conflicts 合併：只移除 needs_merge 角色的舊 conflict，再併本輪
old = [c for c in old_conflicts if c.get("canonical") not in needs_merge]
# 去重鍵 = (canonical, key)：同鍵新輪值覆蓋舊值（new-round wins）
seen = {}
for c in old + all_conflicts:
    k = (str(c.get("canonical", "")), str(c.get("key", "")))
    seen[k] = c
canonical["conflicts"] = list(seen.values())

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

## 8. 角色命令裁剪 + SSOT 分層（2026-09-16，task 09-16-character-commands-trim）

> 角色身份（master 名 / aliases / manual / retryable / conflicts / 完整記錄）
> 以 `analysis.json["characters"]` 為唯一權威來源（角色 SSOT）；術語 SSOT 為
> `glossary.db`；`canonical.json` 僅為 merge 日誌（非 SSOT，不作為角色身份權威）。
> 術語 canonical 行為不變（`_reduce_terms_v2`、`term_conflicts`、術語 glossary 同步照舊）。

### 8.1 角色命令只留 `merge`（`cli.py`）

- `character` CLI 只保留 `merge`；`list` / `edit` / `rebuild` 已移除（非隱藏、非
  deprecate）。角色身份修正走 `nlp-fix fix`（`--canonical` / `--alias-to`），無獨立
  `character edit` 入口。
- `merge` 是既有 reduce 的薄別名：`Orchestrator.run_understanding(extract=False,
  dialog=False, reduce=True)`；無 `--chapters` 假選項（reduce 忽略章號範圍）。
- `merge` 永不讀寫 `canonical.json["characters"]`（角色 SSOT 在 `analysis.json`）。
  既有 `canonical.json` 檔案留檔、不刪、不新增角色寫入；`characters` 鍵結構不變。

### 8.2 helper 模組 `trans_novel/pipeline/character_identity.py`

純函數層（不直接持久化，持久化邊界仍是 `RunStore.save_analysis`）：

```python
normalize_character_aliases(record) -> record   # R4：去 self-alias / 空串 / 重複 / 控制字元
load_character_index(analysis) -> dict[str, dict]   # source→record 索引
find_character_master(analysis, source_or_alias) -> str | None
upsert_character_master(analysis, source, fields, *, manual=True, fill_missing_only=False) -> analysis
attach_character_alias(analysis, alias, master, fields=None, *, manual=True) -> analysis
merge_character_identity(analysis, evidence, aliases=None, *, manual=False) -> analysis   # R9 欄位級合併
```

**fill-missing-only 語意（2026-09-19，`--alias-to` 蓋 master target 事故驅動）**：
`attach_character_alias` 兩處 `upsert` 呼叫一律傳 `fill_missing_only=True`——master
已有值（`_has_value`）的欄位不覆寫，只補空。實證：alias 自身 `target=姐姐` 曾覆寫
master `target=上班族女性（OL）`，前端下拉（`label = target || source`）跟著錯顯。
預設 `False`（覆蓋）保留給 `_reconcile_bible` 的 aliases 並集寫入——reconcile 語意不動。

（`migrate_canonical_characters` 已移除——舊 `canonical.json["characters"]` 一次性
遷移路徑（`canonical_characters_migrated` 標記）已殺；舊書改由逐章證據重 merge。）

**旗標與歸屬不變量（R11）**：

- `manual=True` 永遠贏；`manual=False` 只能作為缺省值，**不得把既有
  `manual:true` 記錄降級**。`upsert_character_master` 與 `merge_character_identity`
  均遵守此語意。
- `attach_character_alias(analysis, alias, alias)` 表示「該 alias 脫離舊 master，
  升為自身 master」；實作必須先從所有舊 master `aliases` 移除該值，再建立/更新
  同名 master，避免同一字串同時是別人的 alias 又是 master（raw→canonical map
  會因迭代順序漂移）。

### 8.3 nlp-fix 角色路徑（`review_loop.py`）

- PERSON/CHARACTER 的 `--canonical` / `--alias-to` 走 `character_identity` → 寫
  `analysis.json`，不寫 `canonical.json`。
- `--alias-to` 嚴格閘（R3）：master 必須已在 `analysis.json` 註冊，否則 `ValueError`。
- 自 alias bug（R4）：`build_canonical_update` 排除 `source == canonical_name` 的 self-alias。
- 前置條件：角色身份修正必須先經 `nlp-fix fix` 落 `analysis.json`；`character merge`
  （extract 關）不重讀手改 X-NER。

### 8.4 understanding 歸併（`understanding.py`）

- `_build_canonical_maps(canonical, analysis)`：角色 canonical maps 由
  `analysis.json["characters"]` 的 source + aliases 建；術語 maps 由 `canonical.json["terms"]` 建。
- 角色 conflict 唯一落點 = `canonical.json["conflicts"]`（本 task 起）；`analysis.json` 不再含
  `character_conflicts` 鍵（一次性遷移：`analysis.pop("character_conflicts")` → remap + F1 剪枝 +
  去重併入 `canonical["conflicts"]`，寫入順序 `save_canonical` 先於 `save_analysis`）。
- `new_chars` 迭代 master（`all_char_canons`），過濾無 `source` 的記錄（`vote_merge_character`
  無證據早退回傳空 base 的 `{}`）。
- `first_run` 查 `analysis.json` 角色（非 `canonical.json`）。
- digest 不變量保留：證據 + aliases 不變 → 零 LLM、`analysis.json` 逐位元不變。

### 8.5 候選匯出（`glossary/export.py`）

- 角色候選（master + aliases）由 `analysis.json["characters"]` 提供
  （`_collect_from_analysis_characters`）；`canonical.json` 僅保留術語候選
  （`_collect_from_canonical` 只處理 `terms`）。

### 8.6 測試

- `tests/test_character_identity.py`：helper 純函數（含 H1 MOVE）。
- `tests/test_nlp_fix_canonical.py`：nlp-fix 角色路徑。
- `tests/test_character_cli.py`：`character merge`（reduce 開關 + `canonical.json["characters"]`
  鍵結構不變回歸）。
- `tests/test_canonical_vote.py` / `test_evidence_merge.py` / `test_glossary_review_loop.py`：
  角色 canonical 相關斷言打 `analysis.json`。

## 9. Facet-aware 角色歸併（2026-09-17，task `09-17-pragmatic-facet-merge`）

> 角色歸併從「逐 key 逐值投票取一贏家」升級為「同 facet 互斥值才投票；
> 不同 facet 並存值做 union（並存），不強行取一」。未知值統一用「不明」，
> 不得自造變體（如「未詳述」「未在本章直接描寫」）。

### 9.1 Absence 集（R1）

- 投票時視為 absence 的值：`None`、空白、`不明*`、`未知*`、`未在本章直接描寫`、`未詳述`。
- 抽樣 tie-break 也拒絕 absence 值（修 与野→未詳述 漏洞）。
- Ingest 邊界漏斗（`_funnel_unknown_variants`）：殘留變體 → `不明`；
  compound 值拆子句、丟棄含占位的子句、保留真實段。

### 9.2 確定性 union + cap（R5，design.md 2.4）

- 平票且抽樣無值時，先試確定性 union（零 LLM）：
  1. 每個已知候選值經 `_split_clauses` 拆子句（`。；！？!?\n` 切分），去占位、去重。
  2. 按 (票數 desc, specificity desc, 字串 asc) 排序，取 top N=3，以 `。` 連接。
  3. 單一子句 → 直接贏；多子句 → capped union。
  4. 記錄 reason `並存`（與 `多數`/`抽樣` 並列）。
- Specificity 代理 = CJK/字母數字字符數（`E CUP` 勝過 `巨乳`）。

### 9.3 逐子鍵 rescue（R3，design.md 2.5）

- LLM 對某 pragmatics 子鍵回空/未知，但章節證據有已知值 → 用證據補救。
- 修 大海渡幸代 7 欄全空（LLM 回 truthy-but-empty dict 繞過 fallback）。

### 9.4 Prompt 契約（R1b）

- 逐章證據提取 + vote_merge 裁決 prompt 必須寫明：未知值一律「不明」，
  不得自造變體。
- `VOTE_MERGE_CHARACTER_SYSTEM` 新增規則 9（facet-aware 歸併）：
  同 facet 互斥值才投票取一；不同 facet 並存值做 union（並存）；未知值一律「不明」。

### 9.5 測試

- `tests/test_canonical_vote.py`：
  - `TestPlaceholderAbsence`：占位值 absence 判定 + ingest 漏斗。
  - `TestUnionCap`：specificity 排序 + N=3 cap + 單子句直接贏。
  - `TestPragmaticsRescue`：LLM 回空 pragmatics 時逐子鍵從證據補救（大海渡幸代 pattern）。

### 9.6 身份欄位 keep-wins（R7b，2026-09-17 live bug）

- 既有 master 記錄的已知 `target`/`reading` 永不覆寫：vote/union/LLM 只在
  既有值缺席/未知時 FILL（fill-only 語意）。
- 實作：`understanding.py` 在 `vote_merge_character` 返回後，若既有記錄
  （`character_identity.load_character_index`）有已知 `target`/`reading`，
  以既有值覆寫 merged 對應欄位。
- 實證：2/18 記錄帶 manual 旗標，flag-gating 不足以保護身份欄位。

### 9.7 Digest-save 過濾（R9，2026-09-17 live bug）

- `characters_digest` 是 **canon-keyed**；save 時按 `all_char_canons` 過濾，
  非 `all_char_sources`（raw source 集合）。
- **early-exit 門也用 canon 集**：`chars_changed` 的 `set(stored_digests) != …`
  比較對象同樣是 `all_char_canons`——用 raw 集比較時，master 名≠raw source
  的書上 digest 命中也不 early-exit，且 needs_merge 空時 `merged_chars` 為空
  → master 記錄在 `new_chars` 重建時被靜默清空（資料丟失級）。
- 舊 bug：master 名不等於任何 raw source 的 canon 的 digest 被靜默丟失
  （7 個主角色在 full re-merge 後丟失 digest，僅 大海渡幸代/ＯＬさん 存活
  因其 master 名同時是 raw source）。
- 修正：`understanding.py` 的 digest save 過濾改為 `k in all_char_canons`。

### 9.8 Conflict 名稱 remap（R10，2026-09-17 live bug）

- `character_conflicts` 含 stale 短名（波多江/柊木/莉々子/静音…），F1 移除
  只匹配當前名 → stale 行無界累積（177 行實證）。
- 修正：F1 移除前，先經 `character_identity.find_character_master` remap
  stale `canonical` 到當前 master；remap 失敗（orphan）→ 丟棄 + `conflict_orphan_dropped`
  log event。
- 語意：stale 名 remap 後的 master 若在 `needs_merge` 中 → 該行被 F1 移除
  （新 merge 會產出新 conflict）；不在 → 保留。
- 落點變更（本 task）：角色 conflict 由 `analysis["character_conflicts"]` 遷移到
  `canonical.json["conflicts"]`；`analysis.json` 刪鍵。remap + F1 剪枝邏輯不變，
  操作對象改為局部 `role_conflicts`（來源：本輪 `all_conflicts` + 一次性遷移 + 遺留行去重）。

### 9.9 Rich 候選提示契約（R12，2026-09-17，task `09-17-review-character-merge-prompts`）

- `VOTE_MERGE_CHARACTER_SYSTEM` 不得聲稱 rich 欄位走 MAJOR VOTING。實際契約：
  身份/語用欄位投票；rich 欄位走 `rich_candidates` + 原始章證據的 facet-aware 高熵綜合。
- `VOTE_MERGE_CHARACTER_USER` 必須分離兩個區塊：
  - `【身份/語用欄位計票（per-key-per-value，非 rich 欄位）】` → `_count_votes` 結果。
  - `【rich 欄位高熵候選（按頻率/具體度/章覆蓋排序）】` → `_rich_candidates` 結果。
- `_rich_candidates(chapter_evidence)` 是純 Python、零 LLM、**不設長度閘**：
  只過濾 `_is_unknown_value` 判定的 absence 值；不得因描述欄位長度丟棄資料
  （見 `llm-output-preservation.md`）。
- `chapters` refs 優先使用證據條目的 `first_chapter`（int），缺省才退回清單位置；
  同值同章重複只保留一個章序 ref，但 `count` 仍記觀測次數。

### 9.10 Pragmatics 子句 / deixis sub-key 投票契約（2026-09-17，task `09-17-merge-prompt-review`）

#### 1. Scope / Trigger

- 觸發：`analysis.json["character_conflicts"]` 實證顯示 `pragmatics.*` 整串 exact-match
  投票失效（`research/vote-distinct-census.md`：`pragmatics.deixis` distinct率 1.00 / 全1票率
  1.00；`target_voice/tenor/act` distinct率 0.98）。同一人物聲音因自由句措辭不同形成
  假平票，污染抽樣值可覆寫更強 surface 證據（莉々子 `アタシ` 7 票 vs `あたし` 1 票）。
- 範圍：僅改 vote/merge 內部計票 leaf；對外 `pragmatics` 仍維持 7 欄扁平字串 schema。

#### 2. Signatures

```python
def _count_votes(entries: list[dict]) -> dict[str, dict[str, int]]
    # pragmatics.* 先拆子句；pragmatics.deixis 另拆 sub-key（self + per-relation）

def _parse_deixis_subkeys(deixis_text: str) -> dict[str, str]
    # "自稱「アタシ」，稱波多江為「秀一」" -> {"self": "アタシ", "波多江": "秀一"}

def _reconstruct_deixis_string(
    resolved: dict[str, str],
    unresolved: list[str] | None = None,
    fallback_deixis: str = "",
) -> str
    # resolved sub-key + unresolved fallback -> 既有 pragmatics.deixis 字串
```

#### 3. Contracts

- 一般 `pragmatics.tenor/stance/act/modality/register/target_voice`：先經 `_split_clauses`
  拆成子句後逐子句投票；未知 / 空值照 `_is_unknown_value` 視為 absence。
- `pragmatics.deixis`：
  - `自稱「X」` / `用「X」自稱` / `以「X」自稱` → `pragmatics.deixis.self = X`。
  - `稱<name>為「X」` / `稱呼<name>「X」` → `pragmatics.deixis.<name> = X`；
    `<name>` 可含 CJK、平假名、片假名、英字（例：`リリ`）。
  - 泛稱 `對方/主角/她/他/你` → deterministic `someone1/someone2`（按出現順序）。
  - 無可解析模式 → `pragmatics.deixis.raw = 原字串`，不得丟資料。
- `pragmatics.deixis.*` 視作 identity-like：不做 union；多數勝；平票時抽樣值必須是
  票倉候選之一才可 tie-break，否則 unresolved（交 LLM）並由 `_reconstruct_deixis_string`
  以 LLM / fallback 的 `deixis` 字串補值。
- 對外合回：`self` → `自稱「X」`；具名 relation → `稱<name>為「X」`；`someoneN`
  → `稱對方「X」`；`raw` 原樣保留。resolved sub-key 永遠優先於 fallback，避免
  污染抽樣值回灌。

#### 4. Validation & Error Matrix

| 條件 | 行為 |
|---|---|
| 7 條 `self=アタシ`、1 條 `self=あたし` | `resolved["pragmatics.deixis.self"] == "アタシ"` |
| `self` 平票，抽樣值不在票倉 | 不採抽樣，該 leaf 進 `unresolved` |
| relation 名含假名（如 `リリ`） | 保留為 relation key，不退回 raw |
| unresolved relation 有 LLM fallback | 合回字串補入該 relation，不丟 LLM 裁決 |
| resolved 已有 sub-key，fallback 為 raw 整串 | 不重複併入 raw |

#### 5. Good / Base / Bad Cases

- Good：莉々子 8 條章證據（7x `アタシ` + 1x `あたし`）→ `self=アタシ`；合回字串含
  `自稱「アタシ」`，不含 `自稱「あたし」`。
- Base：無法解析的 deixis 字串 → `raw` 保留原字串，外部 7 欄 schema 不變。
- Bad：先跑通用抽樣 tie-break 再判 `deixis.*`，會讓結構形抽樣值（dict）無成員護欄覆寫
  surface 票證；已用測試釘住。

#### 6. Tests Required

- `tests/test_canonical_vote.py::TestDeixisSubkeyVote`：
  - `test_deixis_self_majority_wins`：7x `アタシ` vs 1x `あたし`。
  - `test_deixis_unresolved_subkey_filled_from_fallback`：unresolved relation 不丟 LLM fallback。
  - `test_deixis_raw_fallback_not_duplicated`：resolved 存在時 raw fallback 不重複。
  - `test_deixis_kana_relation_parsed`：假名 relation 可解析。
  - `test_deixis_sampling_guard_membership`：抽樣值不在票倉不得 tie-break。

#### 7. Wrong vs Correct

#### Wrong

```python
# 整串 exact-match：8 條同義自由句全變 1 票，污染抽樣值可勝出
counts["pragmatics.deixis"]["稱主角「秀一」，自稱「アタシ」"] = 1
counts["pragmatics.deixis"]["自稱「あたし」，稱波多江為「秀一くん」"] = 1
```

#### Correct

```python
counts["pragmatics.deixis.self"] == {"アタシ": 7, "あたし": 1}
resolved["pragmatics.deixis.self"] = "アタシ"
merged["pragmatics"]["deixis"] = "自稱「アタシ」..."
```

#### Wrong
```python
# prompt 說「各字段計票含嵌套葉鍵」，但 host code 排除 rich：
if _is_rich_leaf(leaf_key):
    continue
```

#### Correct
```python
resolved, unresolved, reasons = _resolve_votes(base, chapter_evidence, _CHARACTER_IDENTITY_FIELDS)
rich_candidates = _rich_candidates(chapter_evidence)
# prompt 明確：vote_counts = identity/pragmatics；rich_candidates = rich 綜合候選。
```

## 10. M3 術語批合併（2026-10-22，task llm-redundancy-fix）

> 術語數量大、thinking floor 每詞全付——`_reduce_terms_v2` 逐詞
> `vote_merge_term` 的 LLM 呼叫形態改批（10-20 詞/請求）。**收尾契約全不變**：
> digest keying、術語 SSOT=`glossary.db`、單詞 fallback 語意照舊，僅換呼叫形態。

### 10.1 Signatures

```python
# trans_novel/agents/analyzer.py
_TERM_BATCH_TOKENS_PER_ITEM = 512   # 單詞 rich 條目輸出下限（token 預估）
_TERM_BATCH_TOKENS_MARGIN = 1024

def vote_merge_term_batch(
    items: list[dict], book_brief: str = "", fallback_out: list | None = None,
) -> list[tuple[dict | None, list[dict]]]
    # 每 item：{source, sampling_entry, term_evidence, aliases}
    # 回傳依輸入序 (merged | None, conflicts)；None = 該詞缺項/壞 JSON/source
    # 不符 → 呼叫方走既有 vote_merge_term 單詞路徑回退（不連坐）。

# trans_novel/pipeline/understanding.py（_reduce_terms_v2 批宿主）
batch_size = self._runtime.config.bible.term_merge_batch_size
```

### 10.2 Contracts

- **config 開關**：`bible.term_merge_batch_size`（`BibleConfig`，預設 20，
  ge=0；`0` = 全走既有單詞路徑，即時回退不動碼）。yaml 預設節同步。
- **Word deterministic-first**：批方法內逐詞先跑純 Python 確定性計票/裁決
  （同單詞路徑），LLM 只作批次綜合；逐詞 source 驗證走既有 `_source_matches`
  白名單閘（known names = {source} ∪ aliases ∪ base.source ∪ 證據字面），
  不新增長度閘。
- **prompt**：`VOTE_MERGE_TERM_BATCH_SYSTEM`（含「逐詞獨立、各項只針對
  其 canonical source、批內不互相參照」明令；簡體主幹與單詞路徑模板族一致）+
  `VOTE_MERGE_TERM_BATCH_USER`——**穩定區前置**（同 M1b 契約）：
  `book_brief → term_blocks（每詞依序）→ index_map → FILL_RULE`。
  輸出形狀 `{"terms": [...]}`，陣列序 = 輸入序。
- **max_tokens 隨批放大**：`N × 512 + 1024`，`llm.max_tokens` 帳面為上限
  ——防截斷（llm-output-preservation 硬契約：批化不得縮詞的輸出預算）。
- **parse/salvage**：count assert（`len(terms) <= N`；超額項為「未請求項」忽略）；
  缺項/壞 JSON 詞 → `fallback_out.append(canon)` + 詞走既有單詞路徑（重試語意，
  記 `term_batch_fallback` 事件）；整批 JSON 錯形 → 全 `None` → 全單詞回退。
- **B2/R3 等價（Gotcha 級偏離，已釘測試）**：批階段已把詞加入
  `term_fallbacks`，**單詞重試成功（未再 append）時必須移除該詞全部出現**
  ——否則誤寫 `merge_fail_streak` + 誤 pop digest，破壞「digest 命中零 LLM
  復用」契約（`test_poc_stable_rerun_zero_rich_votes` 回歸軍）。

### 10.3 Validation & Error Matrix

| 條件 | 行為 |
|---|---|
| `batch_size=0` | 全既有單詞路徑，行為逐位元等價（回退開關） |
| 批內 1 詞缺項/壞 JSON/source 不符 | 該詞 `None` → 單詞回退；其餘照常入庫（不連坐） |
| 整批 JSON 錯形 | 全詞 `None` → 全單詞回退（冪等，不重燒一輪批） |
| 超額項（len(terms) > N） | 忽略未請求項 ≠ 長度型丟棄 |
| 單詞重試成功 | 從 `term_fallbacks` 移除；不誤寫 fail_streak、不誤 pop digest |

### 10.4 Tests Required

`tests/test_term_merge_batch.py`（11 測試）：全命中 / 單詞壞 JSON 局部 salvage /
整批回退 / batch_size=0 等價 / max_tokens 放大斷言（fake provider 捕獲參數）/
B2-R3 等價（fallback 移除後 fail_streak 與 digest 不被污染）。既有
`test_poc_*` 回歸必綠；批 system 模板入 `tests/test_glossary.py` JSON
示例守衛清單。

## 關聯

- `chapter-bible-reconcile.md`：`_reconcile_bible` digest 門控骨架（本檔是它的
  canonical + 投票進化——`merge_character_bible` 已由 `vote_merge_character` 取代）。
- `glossary-guidelines.md` §7：prepare 逐章證據管線 + provenance（同源 digest 概念）。
- `llm-output-preservation.md`：歸併層不丟 LLM 輸出（digest 命中復用是節省不是丟棄）。
