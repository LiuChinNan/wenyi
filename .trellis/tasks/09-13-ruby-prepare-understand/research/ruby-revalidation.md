# Research: ruby prepare/understand 重新驗證

- **Query**: 驗證 ruby 真實資料流、舊案可逆性與欄位/DB 穿透，並以既有程式與唯讀語料建立可重現證據。
- **Scope**: internal
- **Date**: 2026-09-13
- **基準**: HEAD `ac09b757c870b405b852c2d0d4728fd9b437c118`；舊 `ruby-recon.md`、本任務 design/implement 為待審草稿，未作事實依據。

## Findings

### 1. 真實資料流與 inline ruby 消費面

| 路徑 | ruby 狀態 | 證據 |
|---|---|---|
| EPUB DOM → `annotate_epub_resource` | `<ruby>` 的非 `rt/rp` 子文字先遞迴寫入，所有 `rt` 文本 join 後追加 `〘…〙`；模板 DOM 保留 `ruby/rt/rp`。 | [KNOWN · HIGH] `trans_novel/ingest/epub_reader.py:540-555,608-667`；既有測試 `tests/test_ingest.py:1125-1153` |
| `Document → Chapter → Segment` | `Segment.source` 保存 bearing；無獨立 ruby 欄位。 | [KNOWN · HIGH] `trans_novel/ingest/models.py:22-61` |
| `Segment.eff` → translate/review/understand prompt | `eff = source_annotated or source`；未有標註時 bearing 完整送入。翻譯完成後僅從**譯文**剝 `〘…〙`。 | [KNOWN · HIGH] `models.py:38-52`; `pipeline/translation.py:1105-1121`; `pipeline/understanding.py:342-345,391-393` |
| understand raw/eff → analyzer | prompt 接 `eff`，反捏造字面驗證另接 raw `source`；兩者皆未剝 ruby。 | [KNOWN · HIGH] `pipeline/understanding.py:342-345,372-393`; `agents/analyzer.py:761-835` |
| analyzer normalize/merge/vote | schema 有 `reading`；未新增欄位會被白名單丟棄。閱讀欄隨 chapter evidence、merge 與 vote 傳遞。 | [KNOWN · HIGH] `analyzer.py:35-49,597-662,948-1006,1086-1236` |
| seed → DB → export | seed 將 evidence `reading` 寫入 `GlossaryTerm`；DB 有 `reading TEXT`；export 以 DB reading 優先。 | [KNOWN · HIGH] `analyzer.py:684-759`; `glossary/store.py:262-311,800-918`; `glossary/export.py:237-310,325-365` |
| glossary/NLP 字面比對 | glossary `source_matches_text`、NLP surface scan 會先剝 marker；這些消費者看不到 reading。 | [KNOWN · HIGH] `glossary/store.py:332-379`; `nlp/refine.py:593-620,697-760` |
| assemble | 雙語原文由模板 DOM 保留 `<ruby>`，非從 `Segment.source` 重建。 | [KNOWN · HIGH] `assemble/html_renderer.py:94-150`; `assemble/writer_common.py:117-121` |

**結論**：[COMPUTED · HIGH] inline ruby 未在 ingest/state/一般 LLM prompt 消失；它在 glossary/NLP 的「表面匹配」消費面被有意剝除，且 analyzer 未從 bearing 確定性回填 `reading`，所以目前 glossary reading 只可能來自模型/既有寫入路徑。

### 2. 舊案資訊論與邊界驗證

Probe：`uv run python .trellis/tasks/09-13-ruby-prepare-understand/research/ruby_revalidation_probe.py`

實際輸出：

```text
dom_collision A梅〘うめ〙 A梅〘うめ〙 True
partial 梅屋敷櫻子 [0, 5, 12] 梅〘うめ〙屋敷櫻子〘こ〙
multi_rt 山田〘やまだ〙
upsert_nonempty unchanged new
upsert_empty new
final_provisional_empty
```

| 舊案主張/假設 | 結果 | 實證 |
|---|---|---|
| 可由 bearing 唯一恢復每個 ruby base 的起點 | **被反證** | [COMPUTED · HIGH] `A<ruby>梅<rt>うめ</rt></ruby>` 和 `<ruby>A梅<rt>うめ</rt></ruby>` 都由 extractor 輸出 `A梅〘うめ〙`。marker 僅標示 reading 的右界，不記 base 起點。Probe `dom_collision`。 |
| clean offset → bearing offset 可包住包含結尾 marker 的完整 token | **部分成立** | [KNOWN/COMPUTED · HIGH] `ruby_clean_to_bearing` 在 clean 結尾回 `len(source)`，probe 對 `梅〘うめ〙屋敷櫻子〘こ〙` 回 `[0,5,12]`，全 token slice 包兩 marker。實作 `epub_reader.py:677-707`。 |
| `梅〘うめ〙屋敷櫻子〘こ〙` 可當作完整讀音 `うめこ` | **被反證** | [COMPUTED · HIGH] 原字面含未標音 `屋敷櫻`；marker 串接最多得到部分注音 `うめこ`，不是完整 `梅屋敷櫻子` 讀音。此為字串可觀測事實，非語義推測。 |
| 同 surface 不同讀音可由 `clean.find(token)` 決定 | **被反證** | [KNOWN · HIGH] `find` 只回首例；乾淨文本位置到 ruby marker 沒有「哪個 occurrence」或 base 邊界身分。`ruby_clean_to_bearing` 只做偏移映射（`epub_reader.py:677-707`）。 |
| 多 `<rt>` 可保留可分讀音結構 | **被反證** | [KNOWN/COMPUTED · HIGH] extractor `"".join(rt.get_text() ...)`，probe `<ruby>山田<rt>やま</rt><rt>だ</rt></ruby>` 輸出 `山田〘やまだ〙`，rt 分段結構已消失。`epub_reader.py:544-550`。 |

### 3. Analyzer schema、bool、merge/vote 與 DB 寫入

- [KNOWN · HIGH] `_CHARACTER_FIELDS` / `_TERM_FIELDS` 是 tuple 白名單，既有欄位都含 `reading`，不含 `ruby_sense_divergence`：`trans_novel/agents/analyzer.py:35-49`。
- [KNOWN · HIGH] `_clean_field(True)` 和 `_clean_field(False)` 都回 `""`：bool 被排除於 `int/float` 分支，且非 str/dict/list：`analyzer.py:174-184`。所以舊 design 的「bool 視為 true/false 字串、白名單即可穿透」不成立。
- [KNOWN · HIGH] 新欄位若不進 fields，會在 normalize（`analyzer.py:622,636`）、角色 merge（`:987`）、角色 vote（`:1145`）、term vote（`:1226`）四面被移除；欄位加入後，字串形狀可隨既有路徑傳遞。`_count_votes` 對非 rich leaf 以 `str(...).strip()` 計票（`:473-537`）。
- [KNOWN · HIGH] seed 僅有兩個 caller：prepare 的**全書 sample**（不是章級 source）`pipeline/preparation.py:220-224`，以及 understand 的**全書 final analysis** `pipeline/understanding.py:213-230`。兩處不握有「每一 evidence 條目的章 source」，舊案所稱兩者皆章級、可就地傳章 source 不成立。
- [COMPUTED · HIGH] 一般 non-final 且 target 相同的 upsert，新的非空 reading 會覆蓋舊非空 reading（probe `old → new`）；新空值則保留 `new`。SQL 是 `COALESCE(NULLIF(?,''),reading)`，它只保護既有值免於**空**新值覆蓋：`store.py:886-908`。
- [COMPUTED · HIGH] `replace_provisional=True` 的 provisional→final 分支直接 `reading=?`，空 reading 會清掉既有 reading（probe `final_provisional_empty`）；`store.py:853-873`。

### 4. 可重用地圖（現況，不代表設計核准）

| 構件 | signature / caller | 評估 | 實證原因 |
|---|---|---|---|
| `strip_ruby_markers(text)` | `epub_reader.py:670-674`; glossary/NLP/assemble callers | 可直接用於 surface matching | 已是同一 marker regex 的既有共用函式。 |
| `ruby_clean_to_bearing(source, clean_off)` | `epub_reader.py:677-707`; `nlp/refine.py:612,738-759` | 可直接用於 clean span → bearing span | 已為 ruby-aware NLP offset 恢復；不攜帶 ruby base 邊界。 |
| `segment_surface_spans` / `locate_surface_span` | `nlp/refine.py:560-780` | 可重用其 occurrence/bearing 觀念，不能提供 ruby map | 用 clean source 找 surface，並回 bearing；回傳無 rt 或 base pairing。 |
| `Refiner.research/apply` | `glossary/refiner.py:46-102` | 不可作確定性來源 | 是 fast-tier LLM prompt + glossary 寫回，並非 parser。 |
| analyzer normalize/vote/merge | `analyzer.py:597-662,948-1236` | 可沿既有白名單資料形狀傳遞 | reading 已被所有 relevant schema/identity/vote path 消費。 |
| `reading/note/conflicts/extra/meta` | `GlossaryTerm.reading/note` (`store.py:262-294`); conflicts (`:318-328`); `Segment.meta` (`models.py:36`) | reading/note/conflicts 已有不同語意；`meta` 是泛用容器 | 無現有 `ruby_sense_divergence` 欄位；不可聲稱已具專用落點。 |
| prompt reading 規則 | analyzer schema `prompts.py:562-574`；`langprofile.py:63-68`；refiner schema `prompts.py:972-985` | 已有「reading 可空、日文填假名」 | 存在 reading 消費，但未找到明確「依 inline 〘…〙 提取 reading」規則。 |
| prompt 語義差異規則 | glossary extractor/history/refiner `prompts.py:923-925,958-960,979-981` | 已有泛稱「当て字/表記差異捕获两层义」 | 沒有 ruby 欄位、表記/讀音比較輸入或 `ruby_sense_divergence` schema；現有泛稱不構成可驗證的旗標輸出契約。 |

### 5. 唯讀真實語料抽樣

採樣法：`rg -n -m 8 '〘' state/..._All/chapters`，再以 `sqlite3 -readonly .../glossary.db` 查詢。未修改 state 或 DB。

- [KNOWN · HIGH] `state/..._All/chapters/ch11.json:491-500` 的 segment `index=32` 保存 `梅〘うめ〙屋〘や〙敷〘しき〙櫻〘さくら〙子〘こ〙`，`source_annotated=null`；故這個 consumption path 的 `eff` 等於 bearing source。
- [KNOWN · HIGH] 同一 state 的 ruby 例：`ch13.json:4503` 刑部璃憂；`ch13.json:5421` 解交の会；`ch12.json:6447` 大海渡幸代；`ch11.json:787` 龍田川虎太郎。
- [KNOWN · HIGH] 唯讀 SQL 實測 DB 有 `1065` 個 `reading <> ''`；例：`梅屋敷櫻子|うめやしき|梅屋敷|ok`、`龍田川虎太郎|りゅうたがわこたろう|龍田川虎太郎|conflict`、`刑部璃憂|オサカベリウ|刑部璃憂|ok`、`解交の会|かいこうのかい|解交會|ok`。
- [COMPUTED · HIGH] ch11 的完整 marker 串可讀為 `うめやしきさくらこ`，但現 DB 的 `梅屋敷櫻子` reading 為 `うめやしき`；這是可驗證的「既有 reading 不完整」實例，不足以推論其生成原因或全庫空缺率。
- [KNOWN · HIGH] 本抽樣未找到能由程式/資料直接驗證「表記義與讀音義語義背叛」的案例；熟字訓、不規則姓名讀音或讀音不完整不等同此語義結論。

### 6. 現存驗證路徑與 proof gates

`pyproject.toml:56-57` 設定 pytest root 為 `tests`；舊案的 `pytest trans_novel/ingest trans_novel/agents trans_novel/glossary` 不是現存 pytest test path。

實跑：

```text
uv run pytest tests/test_ingest.py tests/test_glossary_agents.py tests/test_glossary.py tests/test_canonical_vote.py -q
234 passed, 6 subtests passed in 0.63s

uv run pytest tests/test_ingest.py::TestEpubIngest::test_ruby_reading_is_embedded_in_source_with_markers tests/test_ingest.py::TestEpubIngest::test_ruby_in_source_disambiguates_azukaru_but_glossary_strips_marks tests/test_glossary_agents.py::TestAnalyzer::test_normalize_chapter_evidence_gate tests/test_glossary_agents.py::TestAnalyzer::test_seed_glossary_merge_replaces_sample_first_chapter -q
4 passed in 0.14s

uv run ruff check trans_novel/ingest/epub_reader.py trans_novel/agents/analyzer.py trans_novel/glossary/store.py trans_novel/nlp/refine.py
All checks passed!
```

便宜、無 LLM、決定性 proof gates：

1. DOM collision：兩個不同 ruby base DOM 必須產生相同 bearing，守住「無 base 起點可逆性」實證。
2. Parser shape：單 ruby、多 `rt`、部分標音、重複 surface 四個 fixture 明確斷言輸出的可觀測資料，而不把未標音字補成讀音。
3. Offset span：clean→bearing 的 end span 必須涵蓋 endpoint marker；重複 surface fixture 必須帶 occurrence，不能默認 `find` 首例。
4. Evidence shape：bool 欄位若使用，驗證 normalize、merge、vote 的實際持久型別；現況 bool 被清空。
5. SQLite merge：non-final nonempty/empty 與 final provisional empty 三個 reading 覆寫語意，固定在 in-memory DB 驗證。

LLM 對表記/讀音語義差異的識別效果仍為 [INFERRED · LOW]；本研究未呼叫真實 LLM，沒有模型效果證據。

## Related Specs

- `.trellis/spec/backend/glossary-guidelines.md` — glossary SSOT、writer 與 reading/export 相關契約。
- `.trellis/spec/backend/llm-output-preservation.md` — analyzer 三閘與白名單/非截斷約束。
- `.trellis/spec/backend/prompts-conventions.md` — prompt schema、reading 欄與 JSON 模板契約。

## Caveats / Not Found

- [KNOWN · HIGH] 本報告未修改產品碼、測試、state 或 DB；probe 僅在 temporary directory 建立 SQLite。
- [KNOWN · HIGH] 真實 state 樣本只證明 bearing/readings 的存在與個別不完整值；不支持空缺率、覆蓋率或模型效果量化。
- 待 oracle 決策核心問題：
  1. [KNOWN · HIGH] bearing 不含 ruby base 起點；獨立 ruby 資料是否必須在 DOM walk 當下保存，或接受無法可靠對應 base 的衍生資訊？
  2. [KNOWN · HIGH] prepare sample 與 understand final seed 都是全書層，沒有單一章 source；reading 的 evidence scope 應如何與 source occurrence 綁定？
  3. [KNOWN · HIGH] `reading` 的「補空」與既有 upsert/final 覆寫語意不同；哪一條既有 DB 分支可被當作 intended authority？

---

## 補證與修正（2026-09-13）

本節保留前述輸出歷史，補足 oracle 指出的可操作驗證；未執行 LLM、未改產品碼/tests/state/DB。

### A. 可獨立重跑的 state 樣本定位

完整 repo-relative run directory：

```text
state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All
```

唯讀查樣命令與實際輸出：

```bash
rg -n -m 5 '〘' "state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All/chapters"
```

```text
.../chapters/ch11.json:491: "source": "彼女の名前は、梅〘うめ〙屋〘や〙敷〘しき〙櫻〘さくら〙子〘こ〙。..."
.../chapters/ch11.json:787: "source": "彼の名前は龍〘たつ〙田〘た〙川〘がわ〙虎〘こ〙太〘た〙郎〘ろう〙..."
.../chapters/ch12.json:6447: "source": "「服食ウイルスの研究チームの、……大〘おお〙海〘かい〙渡〘と〙幸〘ゆき〙代〘よ〙教授？」"
.../chapters/ch13.json:4503: "source": "「刑〘おさ〙部〘かべ〙璃〘り〙憂〘う〙」"
.../chapters/ch13.json:5421: "source": "...『解〘かい〙交〘こう〙の会〘かい〙』..."
```

```bash
sqlite3 -readonly -header -column "state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All/glossary.db" "SELECT source, reading, target, status FROM glossary WHERE source IN ('梅屋敷櫻子','龍田川虎太郎','刑部璃憂','大海渡幸代','解交の会') ORDER BY source; SELECT count(*) AS total_rows, sum(reading <> '') AS nonempty_reading_rows, sum(reading = '' OR reading IS NULL) AS empty_or_null_reading_rows FROM glossary;"
```

```text
source       reading             target       status
刑部璃憂      オサカベリウ         刑部璃憂       ok
大海渡幸代    おうみわだこうだい    大海渡幸代     conflict
梅屋敷櫻子    うめやしき          梅屋敷        ok
解交の会      かいこうのかい       解交會        ok
龍田川虎太郎  りゅうたがわこたろう  龍田川虎太郎   conflict

total_rows=1090; nonempty_reading_rows=1065; empty_or_null_reading_rows=25
```

[KNOWN · HIGH] 1090/1065/25 僅是上述**一個 state DB** 的行數，不是全 repo 或全書種統計；本報告不由此推導空缺率、模型效果或因果。

### B. 已實跑純函式／in-memory probe 補證

命令：

```bash
uv run python .trellis/tasks/09-13-ruby-prepare-understand/research/ruby_revalidation_probe.py
```

新增後實際輸出：

```text
dom_collision A梅〘うめ〙 A梅〘うめ〙 True
partial 梅屋敷櫻子 [0, 5, 12] 梅〘うめ〙屋敷櫻子〘こ〙
multi_rt 山田〘やまだ〙
first_find 梅〘うめ〙と梅〘ばい〙 0 (0, 5) 梅〘うめ〙
clean_bool '' ''
split_meta [(0, '甲。', False, 'tn0_7', ['epub_annotations']), (1, '乙。', True, None, [])]
upsert_nonempty unchanged new
upsert_empty new
final_provisional_empty
```

- [COMPUTED · HIGH] 同 surface 不同 reading 的輸入 `梅〘うめ〙と梅〘ばい〙` 經 `strip_ruby_markers(...).find("梅")` 回 `0`，offset mapping `(0,5)`，只取首例 `梅〘うめ〙`；第二 occurrence 的 `ばい` 未被此 first-find 選到。
- [COMPUTED · HIGH] `_clean_field(True)` 與 `_clean_field(False)` 均實測為 `''`；前節原始碼判讀已獲執行驗證。
- [COMPUTED · HIGH] partial probe 的 clean 是 `梅屋敷櫻子`，可觀察 marker 讀音只有 `うめ`、`こ`，無法從未標音 `屋敷櫻` 生成讀音。
- [COMPUTED · HIGH] `ruby_clean_to_bearing` 將 clean offsets `0,1,len(clean)=6` 對應 bearing offsets `0,5,12`；end=12 是 bearing 字串末端，故 full clean-span slice 包括兩個 marker。

### C. 既有 metadata／normalize／split 接點現況

- [KNOWN · HIGH] `_segment_content(block, anchor, annotation_roots) -> tuple[str, dict[str, object]]` 只為既有 inline nodes 與 EPUB annotations 收集 metadata：`epub_reader.py:509-667`。annotation item 的 `source_start/source_end` 經 `_normalize_html_text(raw_text, offsets)` 從 raw DOM walk 字元邊界映到**normalized bearing text**：`epub_reader.py:483-506,608-666`。
- [KNOWN · HIGH] ruby walk 已在 `base_start=raw_length` 處握有 base 起點，也在 marker append 後持有 reading；但該資訊未寫入任何 metadata。現有 annotation boundary map 不含 ruby occurrence：`epub_reader.py:540-555`。
- [COMPUTED · HIGH] probe 使用**既有** `epub_annotations` meta 形狀（非 ruby meta）與 `split_long_segments([chapter], 2)`；首段保留 deepcopy meta、anchor 與 `cont=False`，續段 `cont=True`、anchor=None、meta 空。實作同樣明定此行為：`segmenter.py:69-107`。
- [KNOWN · HIGH] 不存在名為 `split_segments` 的函式；實際 public-ish 接點是 `split_long_segments(chapters: list[Chapter], max_chars: int) -> None`，`load_document(..., split_segments: int=0)` 僅以參數觸發：`segmenter.py:69-150`。
- [KNOWN · HIGH] `split_long_segments` 按 `len(s.source)` 與 `_split_text(s.source, ...)` 切**bearing**字串，且僅首段複製 meta；沒有 metadata span 的切分、重定位或續段分配程式：`segmenter.py:47-107`。

座標事實表：

| 座標 | 現有來源／用途 | ruby occurrence 若要與 segment 對齊時的已知限制 |
|---|---|---|
| raw DOM walk | `_segment_content` 的 `raw_length` | 可在 ruby walk 當下表示 base/marker，但正規化前含 HTML 排版空白。 |
| normalized bearing | `_normalize_html_text` 輸出 `text`、annotation `source_start/end` | 現有 `Segment.source` 同空間；ruby marker 已包含在此字串。 |
| clean | `strip_ruby_markers` 與 NLP/glossary matching | 用於 surface matching；無 marker/reading/base 邊界。 |
| split bearing | `split_long_segments` | 現存 split 依此字串切；跨切割點 occurrence metadata 的歸屬尚未有可執行契約。 |

[KNOWN · HIGH] 「ruby occurrence metadata 如何經 split 分配、切在 occurrence 中間時如何處理」目前未被程式或 probe 證明；這是待驗收 gate，不能視為既有 metadata 行為。

### D. Refiner／CLI 實際確認與覆寫語意

| CLI | 實際確認／寫入 | 證據 |
|---|---|---|
| `glossary refine --input ... --source ...` | `Refiner.research` 後展示 suggestion；沒有 `--yes` 時 `typer.confirm(..., default=False)`；`--yes` 跳過確認後才 `Refiner.apply`。 | [KNOWN · HIGH] `cli.py:1966-2059` |
| `glossary-refine <input> <source>` | 預設 dry-run；只在 `--apply` 寫入，使用 `resolve_term`，若 suggestion reading 非空另 `set_term_field`。 | [KNOWN · HIGH] `cli.py:3112-3220`; 回歸 `tests/test_cli.py:3183-3250` |

[KNOWN · HIGH] `Refiner.apply(store, suggestion, chapter=None) -> str` 自身沒有確認；它 `validate_term_claim(writer="refiner")` 後呼叫普通 `upsert_term`：`glossary/refiner.py:79-102`。

[KNOWN · HIGH] 對 `Refiner.apply` 的普通 upsert：target 不同→保留既有 target、寫 conflict（`store.py:909-916`）；target 相同→新**非空** reading、gender、note 覆寫舊值，aliases union（`:886-908`）。空 reading/note 不覆蓋舊值。這是 conflict 保護範圍與 metadata 合併範圍的實際分界。

[KNOWN · HIGH] `glossary refine` 的 `existing_entry_context` 是 DB entry 的 `source/target/reading/type/aliases/note` 組字串，沒有 chapter 或 occurrence evidence：`cli.py:2016-2031`。它不能直接指定某個 ruby occurrence。

[KNOWN · HIGH] `_term_chapter_context(store: Any, source: str, window: int=80) -> str` 讀 `store.load_chapters()`，以 `" ".join(s.source ...)` 後 `full.find(source)` 取**第一個** literal occurrence 的固定窗口：`cli.py:3093-3109`。`glossary-refine` 才把它附到 `existing_entry_context`（`:3164-3176`）。它不讀 NLP sidecar、無 `nlp.refine` 呼叫、沒有 tok/NER 前置需求；可保留 bearing marker，但不能指定 occurrence。

[KNOWN · HIGH] `nlp.refine.segment_surface_spans(tok, source, surface)` 需要 sidecar `tok`，用 clean source 比對後回 bearing offsets：`nlp/refine.py:560-620`；其用途是 NLP surface 對齊，並非 glossary refiner 的既有依賴。

### E. prompt 既有片段與構造語義例

- [KNOWN · HIGH] `GLOSSARY_EXTRACTOR_SYSTEM` 已有「当て字/表記差異须捕获两层义」：`trans_novel/agents/prompts.py:923-925`；history/refine 亦有相同泛稱：`:958-960,979-981`。
- [KNOWN · HIGH] `reading` schema 只說「讀音(可空)」，analyzer entity schema 位於 `prompts.py:562-574`，refiner schema 位於 `:972-985`；上述模板未找到 `ruby`、`〘`、或「從 inline ruby 抽取／用於表記-讀音比較」的明確指示。這是既有泛稱規則與 ruby-specific 指示的事實區分，非模型效果判定。
- [FRAME · LOW] 本次僅以構造對照表達人指定的語義種類：`<ruby>友<rt>てき</rt></ruby>` 表示「友／てき」的分歧例，`<ruby>友<rt>とも</rt></ruby>` 表示普通對照。兩者不是真實小說語料、未送入 LLM、不可用來主張模型能識別；也不可把当て字或熟字訓一律歸為語義背叛。

### F. 測試路徑核實

[KNOWN · HIGH] `tests/test_nlp_surface.py` 存在，且本次實跑；正確 ruby 既有測試仍是 `tests/test_ingest.py::TestEpubIngest::test_ruby_reading_is_embedded_in_source_with_markers` 與 `...::test_ruby_in_source_disambiguates_azukaru_but_glossary_strips_marks`（`tests/test_ingest.py:1125-1153`）。

實跑命令：

```bash
uv run pytest tests/test_nlp_surface.py tests/test_ingest.py::TestEpubIngest::test_ruby_reading_is_embedded_in_source_with_markers tests/test_cli.py::TestGlossaryCliBoundary::test_glossary_refine_dry_run_and_apply -q
```

實際輸出：`50 passed in 0.20s`。

### G. 主調度者最終核對（2026-09-13）

- [COMPUTED · HIGH] 重跑 `uv run python .trellis/tasks/09-13-ruby-prepare-understand/research/ruby_revalidation_probe.py`：exit 0，DOM collision、first-find、bool、split meta、SQLite 覆寫輸出與 §B 一致。這是舊案反證，不是新 metadata P0 通過。
- [COMPUTED · HIGH] `uv run ruff check .trellis/tasks/09-13-ruby-prepare-understand/research/ruby_revalidation_probe.py`：`All checks passed!`。
- [COMPUTED · HIGH] `python3 ./.trellis/scripts/task.py validate .trellis/tasks/09-13-ruby-prepare-understand`：7 條 implement / 5 條 check context 全通過；glossary spec 超 32KB 注入上限警告仍存在，已在計畫要求直接讀完整相關章節。
- [COMPUTED · HIGH] 三份規劃文件逐一執行 `git diff --no-index --check /dev/null <prd.md|design.md|implement.md 的完整 task 路徑>`：無 whitespace 診斷，涵蓋尚未 tracked 的文件。
- [KNOWN · HIGH] 最終讀取 `task.json` 仍為 `planning`；未執行 start、產品實作或 commit。P0 metadata prototype 與語義模型效果仍待驗證。
- [KNOWN · HIGH] 結尾 `git status --short` 出現本次編輯範圍外的新 dirty 路徑（例如 glossary spec、NLP util/grep 與其測試）；未納入本次修改或回復。前述 pytest 數字是研究當時的基線，不代表之後整個工作樹仍已全面驗證。
