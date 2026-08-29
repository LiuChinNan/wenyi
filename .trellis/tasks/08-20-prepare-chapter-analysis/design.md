# Design — prepare 逐章分析三階段證據管線

## 現況(實證)

- `prepare` = `Orchestrator.prepare_for_translation` (orchestrator.py:1058-1084) → `prepare()` + `_build_understanding()`
- `_prepare_locked` (:784-860):`_sample_text(doc)` (:992-1044,3 點抽樣首/中/尾章各 2800 chars)→ `Analyzer.analyze` (analyzer.py:26-50,strong tier,style/characters/terms)→ `seed_glossary` (:52-90,硬編 `first_chapter=0`)→ `save_analysis` → manifest initialized
- `_build_understanding` (:1218-1278):逐章 digest(fast tier,並行,prescan_concurrency)→ `chapter.meta["source_digest"]` → `Synopsizer.book_synopsis` (synopsis.py:36-49,map-reduce `_REDUCE_BUDGET=12000`)→ `analysis["book_synopsis"]`
- 資料模型:`Chapter.meta` dict 自由擴展;`analysis.json` 書級;`glossary.db` sqlite3 僅術語庫

## 目標模型

三階段證據管線:

```
prepare_for_translation
├─ Phase 1 抽樣熱身(不變):3 點抽樣 → Analyzer.analyze(strong) → seed_glossary → analysis.json
│   角色:context seed + 早期 glossary;不再是最終書級 scope
├─ Phase 2 逐章 map(擴展 _build_understanding):
│   每章 = digest(fast,既有) + analyze_chapter(cheap,新增) → chapter.meta
│   meta["source_digest"] + meta["chapter_analysis"]{characters[], terms[], style_delta}
├─ Phase 3 書級 reduce(新增, _build_understanding 尾):
│   a. characters/terms 純 Python 合併 → 覆寫 analysis.json
│   b. style_delta 聚合 → analysis["style_deltas"];style 主欄位維持抽樣 strong SSOT
│   c. glossary 重 seed(真實 first_chapter)
```

## 變更清單

### 1. `trans_novel/agents/analyzer.py` — 新增 `analyze_chapter`

```python
def analyze_chapter(self, source_text: str, book_brief: str) -> dict[str, Any]:
    """逐章分析(cheap tier):該章角色/術語/風格偏差。失敗回退 {}。"""
    if not source_text.strip():
        return {}
    system = prompts.render("analyzer_chapter_system", src=self.src, tgt=self.tgt)
    if "<X-NER" in source_text:
        system += "\n" + prompts.INLINE_ANNOTATION_RULE
    user = prompts.render("analyzer_chapter_user", src=self.src, tgt=self.tgt,
                          book_brief=book_brief or "（无）", source=source_text[:8000])
    try:
        data = self._ask_json(system, user, tier="cheap")
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    data["characters"] = self.dict_items(data.get("characters"))
    data["terms"] = self.dict_items(data.get("terms"))
    data["style_delta"] = _text(data.get("style_delta"))
    return data
```

- 失敗回退 `{}`(對齊 `digest_chapter` 回退 `""`,Agent 契約:單章失敗不斷管線)
- shape 與書級一致:characters `{source,target,reading,gender,note}`、terms `{source,target,type,note}`

### 2. `trans_novel/agents/prompts.py` — 新增 `analyzer_chapter_system` / `analyzer_chapter_user`

- system:你是逐章分析器。給定全書風格基準(book_brief)與單章源文,輸出該章 JSON:出現的角色(僅限本章新出現或重要者,含 source/target/reading/gender/note)、術語(source/target/type/note)、與全書基準的風格偏差 style_delta(無偏差給空串)
- user:book_brief + 章源文(≤8000 chars)
- 中文 prompt,line-length 100 豁免

### 3. `trans_novel/pipeline/orchestrator.py` — `_build_understanding` 擴展

- todo 迴圈 (:1235-1261):每章缺 `meta["chapter_analysis"]` 時 submit `analyze_chapter(src, book_brief)`;book_brief = `self.analyzer.style_brief(analysis)`(抽樣分析,僅算一次)
- 同一 ThreadPoolExecutor、同一 workers;落盤全在主執行緒原子寫
- 逐章落盤 `meta["chapter_analysis"]` + `save_chapter`;事件 `book_understanding_chapter_analysis_saved`
- Phase 3 彙總(在 book_synopsis 之前或之後,digests 組裝後):

```python
# a. characters/terms 純 Python 合併
merged = self._merge_chapter_evidence(loaded, chapters)  # {characters:[], terms:[], style_deltas:[]}
if merged["characters"] or merged["terms"]:
    analysis["characters"] = merged["characters"]
    analysis["terms"] = merged["terms"]
if merged["style_deltas"]:
    analysis["style_deltas"] = merged["style_deltas"]
store.save_analysis(analysis)
# c. glossary 重 seed(真實 first_chapter)
glossary = GlossaryStore(store.glossary_path)
try:
    self.analyzer.seed_glossary(glossary, analysis, first_chapter_from_merge=True)
finally:
    glossary.close()
```

### 4. 純 Python 合併 `_merge_chapter_evidence`(orchestrator.py 靜態方法)

- 遍歷 manifest 章序的 `meta["chapter_analysis"]`
- characters/terms 依 `source` 歸一化(trim;保留原串做 key,不 casefold 中文)去重;同名合併:first_chapter=min 章序、note 衝突時優先非空且較長者、gender 非空優先
- style_deltas:收集非空值,去重後存 list
- 回傳 `{"characters": [...], "terms": [...], "style_deltas": [...]}`
- 純計算、零 LLM → 每次重算自愈,續跑不需 marker

### 5. `trans_novel/agents/analyzer.py` — `seed_glossary` 支援真實 first_chapter

- 現行硬編 `first_chapter=0` (:68, :85)
- 方案:merge 時把 `first_chapter` 併入 entry;`seed_glossary` 讀 `ch.get("first_chapter", 0)`;抽樣熱身呼叫不帶 → 仍 0(向後相容)

### 6. 事件日誌

- 新增 `book_understanding_chapter_analysis_saved`(chapter, characters 數, terms 數)
- 彙總完成 `book_scope_aggregated`(characters 數, terms 數, style_deltas 數)

## 相容性

- 老 analysis.json 無 `chapter_analysis`:merge 遍歷時跳過空章節,不崩;最終若無任何證據,analysis 保持原樣
- 老章節無 `meta["chapter_analysis"]`:todo 判定 `not ch.meta.get("chapter_analysis")` → 自動補跑
- `seed_glossary` 簽名相容:新參數帶預設值

## 不做(Cut)

- 不做 style 二次 strong reduce(style_delta 僅聚合 notes;style SSOT 維持抽樣 strong)
- 不做實體解析(僅 source 字串歸一化;同名異形殘留重複 v1 接受)
- 不新增 config 面(沿用 `book_understanding` + `prescan_concurrency`)
- 不拆 schema version
- 不重構 digest/`_build_understanding` 既有流程

## 成本

每章 +1 cheap LLM call(digest fast 既有)。strong 仍僅抽樣 1 次 + 既有 reduce。並行度不變。