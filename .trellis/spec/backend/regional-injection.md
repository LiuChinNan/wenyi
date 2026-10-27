# Regional 規範注入與參考詞庫（2026-10-24）

> 範圍：`trans_novel/regional/`、`Config.regional`、`PipelineRuntime.regional`、
> 翻譯／標題／審校／潤色／術語 producer 的注入點。
> 本文件記錄**現行實作**，不是提案。觸發條件：改 config key、DB schema、
> stage 文件清單、prompt 注入點、或 `regional-build` 行為時，必讀。

---

## 1. Scope / Trigger

`regional` 是「台灣區域用語參考層」的 feature namespace，不是地理區域設定，
也不是 glossary：

- **vendor 規範文件**：localization-tw 的 9 份 `.md`，依 stage 注入 system prompt。
- **參考詞庫**：單一 `state/regional_reference.db`，存 `zh->zh_TW`／
  `ja->zh_TW` 對照，逐批只注入命中 rows。
- **不是**每書 `glossary.db`；regional rows 不可寫回 glossary SSOT。

分層：

```
Config.regional（預設 enabled=false）
  enabled / vendor_path（build only） / db_path / target_langs /
  max_rows_per_batch / stage_files（預設 {}，vendor 文件 opt-in）
  → RegionalContext（db_path + max rows；預設不載 vendor 文件）
  → Agent.regional_lookup（translator/title 命中 rows）
  → user `【區域用語參考】`（動態）
```

源語 guide 與 `TARGET_ZH_TW_RULE` 走 `prompts.py`/`langprofile.py` 的既有注入，
不屬於 regional context；vendor 文件預設不進 prompt。

權威順序：本地 `PUNCT_RULE_TW`（zh_TW）／`PUNCT_RULE`（其它 target）／`PRAGMATIC_FAITHFULNESS`／glossary 錨點／
角色語用鎖／風格指南 ＞ vendor 通用指導。vendor 文件只作 stage reference，
不得整份塞進 `$lang_guidance`。

## 2. Signatures

### Config（`trans_novel/config.py` `RegionalConfig`）

```python
regional.enabled: bool = False
regional.vendor_path: str = ""                 # 空 → env → 相鄰 repo
regional.db_path: str = "state/regional_reference.db"
regional.target_langs: list[str] = ["zh_TW"]   # gate；不是展示用
regional.max_rows_per_batch: int = 20          # ge=0
regional.stage_files: dict[str, list[str]]     # 預設 DEFAULT_STAGE_FILES = {}
```

`RegionalConfig` 是 `extra="forbid"`；舊 key `only_target_langs`／`stage_docs`
不再接受。

### CLI

```bash
uv run trans-novel regional-build [--vendor PATH] [--db PATH]
```

`--vendor` 未給：`config.regional.vendor_path` → `LOCALIZATION_TW_PATH` →
相鄰 `github.ai.translate.localization-tw`。
`--db` 未給：`config.regional.db_path`。
`--vendor`／`--db` 可臨時覆寫。`regional-build` 免 API key 檢查。

### DB（`trans_novel/regional/store.py`）

```sql
PRAGMA user_version = 1;
CREATE TABLE regional_terms (
  pair   TEXT NOT NULL,
  source TEXT NOT NULL,
  target TEXT NOT NULL,
  domain TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (pair, source, target)
);
```

不建 `regional_meta`、`aliases`、`status`、`seed_source`；不另建索引
（複合主鍵已覆蓋 `pair + source` 左前綴）。允許 pair：
`zh->zh_TW`、`ja->zh_TW`。

### Functions

```python
compile_stage(stage, docs, stage_files=None, *, src="") -> str
load_vendor_docs(root) -> dict[str, str]
seed_from_vendor(db_path, vendor_path) -> dict[str, int]
seed_rows(db_path, rows) -> int
rows_in(db_path, pair, text, limit=20) -> list[RegionalTerm]
RegionalContext.from_config(config) -> RegionalContext
```

## 3. Contracts

### Vendor file IDs

`skill`, `vocabulary`, `terminology_workflow`, `linguipedia_cross_strait`,
`chinese_traditional`, `english`, `japanese`, `translation_challenges`,
`tools_resources`。清單是 `SKILL.md:157-168` 的 9 份，不得用
`references/*.md` glob 取代。

`stage_files` 支援 `file_id@src` 條件：

- `japanese@ja`：只有 source=ja 載入（zh/en 不載入）。
- `english@en`：只有 source=en 載入。
- 無條件 id：所有 source 載入。
- 未知 file_id：`ValueError`（配置錯）；單檔缺失：warning＋跳過；全缺：空串。

**預設注入策略**：`regional.stage_files = {}`，預設**不注入任何 vendor 文件**；
只有短 guide、本地契約與命中 DB rows 進 prompt。需要 vendor 文件時由 config
顯式 opt-in；建議值：

- translate（可選）：`skill`、`vocabulary`、`chinese_traditional`、
  `japanese@ja`、`english@en`。
- title／polish（可選）：`vocabulary`、`chinese_traditional`。
- review：**忽略**；review path isolation，即使 opt-in 也不注入 vendor 文件／rows。
- glossary_fam（可選）：`vocabulary`、`terminology_workflow`、
  `linguipedia_cross_strait`。
- `translation_challenges`、`tools_resources`：**reference-only**，不建議
  注入任何 stage。`skill` 不再用 `ALL` 無條件套到所有 stage。

### Prompt injection

- **system**：`Agent._with_regional_system` 在 `prompts.render()` 之後附加；
  block 空 → 原字串，維持既有 bytes。
- **user**：`Agent._with_regional_terms` 只在命中 rows 非空時附加
  `【區域用語參考（僅列本批命中；依語境判斷，不硬套）】`；零命中不改 user。
- **不新增模板 placeholder**：`$regional_terms` 草案已作廢；append-only。
- **pair**：`RegionalContext.rows_for(src,tgt,text)`：
  `zh`／`zh_CN` → `zh->zh_TW`；`ja` → `ja->zh_TW`；非 zh_TW target → 空。

已接線：

| 位置 | system block（預設） | user rows |
|---|---|---|
| `agents/translator.py` `_call_batch` | no；有 opt-in 才 append | 當批源文 |
| `pipeline/translation.py` `render_title_batch` | no；有 opt-in 才 append | 標題文本 |
| `agents/reviewer.py` `build_messages`／`review_result` | **no** | **no** |
| `agents/review_loop.py` `ReviewAgentLoop` | **no** | **no** |
| `agents/review_loop.py` `ReviewConflictArbiter` | **no** | **no** |
| `agents/review_fixer.py` | **no** | **no** |
| `agents/polisher.py` 三模式 | no；有 opt-in 才 append | no |
| `glossary/extractor.py`（extractor/history） | no；有 opt-in 才 append | no |
| `agents/analyzer.py`（canonicalize/vote×2） | no；有 opt-in 才 append | no |
| `glossary/refiner.py`、`agents/glossary_reviewer.py` | helper 已備；CLI 未掛 context | no |

**Review path is intentionally isolated（2026-10-25 `a4024fc`）**：reviewer、
review-loop、conflict-arbiter、fixer **不接** `RegionalContext`；即使
`regional.stage_files.review` 有值，也不注入 vendor 文件；也不注入 regional
rows。避免參考詞庫把 review 的問題判斷帶向「照詞表改」而非語境判斷。
`PipelineRuntime._attach_regional()` 的實際映射只有：

```python
mapping = (
    (self.translator, "translate"),
    (self.polisher, "polish"),
    (self.extractor, "glossary_fam"),
    (self.analyzer, "glossary_fam"),
)
```

`pipeline/translation.py::render_title_batch` 是唯一直接讀
`runtime.regional.block("title")` / `rows_for(...)` 的 title 路徑；不在 mapping
內，不影響 review isolation。

### DB 内容契約

- `seed_from_vendor` 只替換 `zh->zh_TW`（DELETE 該 pair 後 INSERT），保留
  curated `ja->zh_TW`；`ja->zh_TW` 只能由 `seed_rows` 的 curated/test fixture 寫入。
- `zhconv` 可用時，seed 對 vendor 繁體來源產生簡體變體；缺 `zhconv` 時
  warning、不偽造。
- `rows_in` 先按 pair 過濾，再做 NFKC＋ASCII 邊界匹配；DB 缺失／schema
  不符／查詢失敗 → 空 list，不 raise。
- `domain` 空字串合法；target/source 長度 ≤64，target 不得含假名／々／
  含日文括註。

### Runtime 生命週期

`PipelineRuntime.__init__` 建一次 `RegionalContext`，`_attach_regional()`
只掛到 translator / polisher / extractor / analyzer；reviewer、review-loop、
conflict-arbiter、fixer 不掛（review path isolation）。
**唯一重建點是 `apply_language()`**（source 變更或 manifest 恢復時都會經過它）；
`apply_manifest_languages()` 只先改 target 再呼叫 `apply_language()`，不得再自行
重建一次，避免重複載入與重掛。預設 enabled=false → block 空、lookup None，
prompt bytes 不變。

**不變式（2026-10-25 更正）**：`apply_language()` 的 agent 迴圈必須覆蓋
`PipelineRuntime` 持有的**每一個** `Agent`（凡 `Agent.__init__` 綁過
`self.src = config.source_lang` 者）。曾漏 `dialog_attributor`，使其 `src` 停在
`"auto"`，`_is_candidate` 對 `src != "ja"` 一律回 `False` → 全書對話歸屬
零候選、零 LLM，卻仍蓋 `dialog_fingerprint` 而永久不重入（實證見
`chapter-bible-reconcile.md` §15.8 W2）。回歸：
`tests/test_dialog_prefill.py::TestDialogSourceLanguagePropagation::test_apply_language_covers_every_agent_holding_src`
以屬性掃描（非硬列清單）守此不變式。

## 4. Validation & Error Matrix

| 條件 | 行為 |
|---|---|
| `regional.enabled=false` | 不讀 vendor、不開 DB；block 空、lookup None |
| target 非 zh_TW 族 | context disabled |
| target 不在 `target_langs` | context disabled |
| review / fixer / loop / arbiter | 不接 regional；即使 `stage_files.review` 有值也不注入 vendor/rows |
| vendor 目錄缺檔 | 逐檔 warning＋跳過；不 raise |
| vendor 全缺 | stage block 空串；pipeline 繼續 |
| `stage_files` 未知 file_id | `compile_stage` raise `ValueError`；context catch 後 blocks 全空＋warning |
| DB 檔不存在 | `rows_in` 回 `[]` |
| `PRAGMA user_version != 1` | warning＋`[]`，不自動遷移 |
| DB 查詢錯誤 | warning＋`[]` |
| pair 不支援／text 空／limit ≤0 | `[]` |
| seed target 含假名／々／日文括註 | 該列跳過 |
| seed source/target 空或 >64 chars | 該列跳過 |
| `zhconv` 未安裝 | seed 只存 vendor 原文＋warning |
| `regional-build` vendor 缺失 | `FileNotFoundError`；CLI exit 1 |
| config 使用舊 key `stage_docs`／`only_target_langs` | `extra=forbid` 配置載入失敗 |

## 5. Good / Base / Bad Cases

- **Good**：`enabled=true`、`target_langs=[zh_TW]`、DB 存在；預設
  `stage_files={}`，translate 只載本地 guide＋命中 rows；新 guide 後
  ja→zh_TW 實測 system **5,797 chars**（`llm_request_logs.jsonl`；舊 3,359
  是 guide 擴充前樣本，勿沿用）。Reviewer 無 vendor 文件、無 regional rows，
  `tests/test_regional.py` 守 system <6000 chars；無命中時 user 逐 byte 不變。
  需要 vendor 文件時才在 config 顯式 opt-in。
- **Base**：`enabled=false`（預設）；所有 block 空、lookup None；既有
  translator/reviewer/polisher prompt 與舊版相同。
- **Bad**：把 9 份全文塞進 `$lang_guidance`／Reviewer system；或把
  `japanese.md` 無條件給 zh 任務；或把 `translation_challenges`／
  `tools_resources` 當 review 指令；或把 regional rows 注入 review/fixer/
  loop/arbiter；或把 regional rows 寫回 glossary。

## 6. Tests Required

```bash
uv run pytest tests/test_regional.py tests/test_newfeatures.py -q
uv run pytest tests/ -q
uv run ruff check trans_novel/ tests/
uv run trans-novel regional-build --db <temp>
```

`tests/test_regional.py` 的 assertion points：

- loader：9 個 file_id、SKILL frontmatter 已剝除。
- manifest：shell 在首位、宣告順序、未知 id raise、全缺空串、
  `english@en`／`japanese@ja` 條件。
- store：vendor seed >0、重跑同 counts、`ja` 不被偽造、pair 隔離、
  繁體/簡體來源命中、kana target 拒收。
- context/runtime：`target_langs` gate、enabled 時 lookup 可用但預設 block 空、
  disabled 不改 prompt、en→ja `apply_language` 後 conditional file 消失。
- 注入：translator 預設只含 rows、不含 vendor block；opt-in 時才含指定文件；
  reviewer 不載 vendor 文件、不含 regional rows，system <6000 chars；
  review-loop／arbiter／fixer 也不得因 config opt-in 而出現 regional 區塊；
  disabled 時全部不含 regional 區塊。
- 語言污染：`src=zh` 的 Reviewer system 不含
  `日文小說稱呼與聲音表演`（`HONORIFIC_PROSODY_POLICY` 只在 ja 注入）。
- review isolation 回歸應直接斷言「無 `【區域用語參考`」與「無 vendor
  `【參考文件`」，不能只靠 `regional.enabled=false` 間接覆蓋。

目前實測（離線／單元範圍）：`tests/test_regional.py` 19 passed；
`tests/test_newfeatures.py` 19 passed；
`pytest tests/ -m 'not slow and not integration'` → 2085 passed / 12 skipped /
2 deselected；ruff clean；`regional-build` 兩次同列數（idempotent）。
完整 `pytest tests/` 會包含 2 個 Strata 真機 smoke，需 `STRATA_API_KEY` 與
可用 endpoint，未在本機驗證。

## 7. Wrong vs Correct

### 7.1 把 vendor 全文當 guide

**Wrong**：把所有 `.md` 塞進 `$lang_guidance`，讓 vendor 標點/歧義規則覆蓋
本地 `PUNCT_RULE_TW`（或非 zh_TW target 的 `PUNCT_RULE`）／`PRAGMATIC_FAITHFULNESS`。

**Correct**：短 guide 留在 `langprofile`；vendor 全文走 `stage_files`，
shell 宣告本地契約優先。

### 7.2 使用舊 config key

**Wrong**：

```yaml
regional:
  only_target_langs: [zh_TW]
  stage_docs:
    translate: [vocabulary]
```

**Correct**：

```yaml
regional:
  target_langs: [zh_TW]
  stage_files:
    translate: [skill, vocabulary, chinese_traditional,
                japanese@ja, english@en]
    review: []
```

### 7.3 共用 config 寫死 vendor 絕對路徑

**Wrong**：

```yaml
regional:
  vendor_path: /Users/alice/projects/github.ai.translate.localization-tw
```

**Correct**：省略 `vendor_path`（用 env 或相鄰 repo），或只寫在未進版控的
本機 config：

```bash
export LOCALIZATION_TW_PATH=/path/to/localization-tw
```

### 7.4 無條件注入日文/英文參考

**Wrong**：

```yaml
translate: [vocabulary, chinese_traditional, japanese, english]
```

**Correct**：

```yaml
translate: [skill, vocabulary, chinese_traditional, japanese@ja, english@en]
```

### 7.5 把 regional rows 當 glossary

**Wrong**：把 `regional_terms` 的 row upsert 進每書 `glossary.db`。

**Correct**：regional 是唯讀參考；glossary 仍只由 extractor/refine/
resolve/seed 寫入，region rows 只 append 進 user prompt。

### 7.6 在 review/fixer/loop/arbiter 注入 regional rows

**Wrong**：

```python
# reviewer.build_messages：把命中的 regional rows 塞進 review user
rows = self.regional_lookup(self.src, self.tgt, "\n".join(sources))
user = f"{user}\n{render_terms(rows)}"
```

**Correct**：

```python
# reviewer/fixer/loop/arbiter 不接 regional；review 只看 source/target/
# glossary 錨點與角色語用。regional rows 只給 translator/title。
messages = self.build_messages(sources, targets, glossary_terms=...)
```

## 8. 預算（現行量測）

- `llm.max_tokens=100000` 是**每個請求** input+output 總帳；兩個併發請求各
  100,000（合計 200,000），`LLMClient` 不會自動除二。
- **預設**（`stage_files={}`）：ja→zh_TW translate 新 guide 後實測 system
  **5,797 chars**（`state/<book>/llm_request_logs.jsonl`）；只有 guide＋命中
  rows。舊 zh 樣本 3,359 chars／est 2,788／餘裕 97,212 是 guide 擴充前量測，
  不得直接當現值。
- 若 config opt-in translate 文件（skill/vocab/chinese），舊量測 system 約
  29,378 chars、est 21,373、餘裕 78,627；guide 擴充後須重測，這是可選實驗，
  不是預設。
- ja 來源 opt-in `japanese.md` 再增加約 15k chars；仍低於 100k。
- all-9 system est 75,150 與 review 49,088 chars 都是歷史壞版；不作任何
  stage 驗收配置。Review 的舊 `reviewer_system` 量測 1,919 chars 也是 guide
  前樣本；現行 review 無 vendor/rows，回歸只守 <6000 chars。
- 超限依 design stop rule 裁文件；但 49k 事故的判準是**任務不相關/重複**，
  不是等到 100k 才處理。

## 9. 已知缺口

- `Refiner`／`GlossaryMerger` CLI 未掛 regional block（helper 已備）。
- `zhconv` 是 build-time optional（dev dependency）。
- `$target_rules` 仍以 pair 為鍵且只有 `ja` 資料；`zh/en` target invariant
  未另案重構。
- vendor 文件內的半形標點與本地 `PUNCT_RULE` 衝突；預設不注入 vendor，
  只有 opt-in 時才靠 shell 裁決；177B 真樣本效果尚未實測。
- review path 不接 regional 是**刻意契約**，不是待補缺口；若要恢復，必須
  另立 review 預算與污染測試，不能只把 `regional` 參數塞回去。
