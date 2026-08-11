# Oracle 高階審查 — `git diff HEAD`（r18-register-keep 本地修改）

> 本檔由 orchestrator 依 @oracle (ora-1) 唯讀審查結果落盤。Oracle 為 read-only，不寫碼；重構執行另派 @fixer。

**結論：[KNOWN][HIGH] 不可 commit。**
目前 diff 完成部分基礎能力，但**不能達成 R-18 語域守恆主目標**；`--nlp` 缺依賴時違反既定 skip 契約；LLM 輸出仍可污染 glossary metadata；raw exception 持久化未全域清除。
驗證：`ruff check`、`uv lock --check`、`tests/test_nlp_real.py` 6/6 通過；相關測試集 161 passed + 1 failed（test_cli.py:520 os-release mock 隔離問題，見下）。

---

## 1. First-principles 判斷

[FRAME][MED] 問題不是「加 HanLP」。問題是：

> 如何讓**源文事實**與**已核准譯法**成為兩個不同權威，防止模型把已軟化譯文反向凍結成 glossary SSOT？

目前混淆三件事：

```text
源文可觀測事實             翻譯中觀測到的映射              已核准全書譯法
NLP token / POS / NER  ->  extractor LLM candidate  ->  glossary.db SSOT
```

`nlp/ch*.nlp.json` 屬第一類。`GlossaryTerm` 應屬第三類。Extractor/refiner 模型輸出是第二類，不能天然當第三類。

[KNOWN][HIGH] 現有設計把 NLP 當 extractor prompt 增強；`GlossaryExtractor` 仍要求 target 出現於已產生譯文，`trans_novel/glossary/extractor.py:149-154`。所以 NLP 能提高「發現 source 詞」機率，但不能產生「被軟化後譯文中不存在」的固定直白 target。

---

## 2. Findings

| file:line | severity | category | evidence | 建議重構 | accept/reject + 理由 |
|---|---|---|---|---|---|
| `.trellis/tasks/08-10-r18-register-keep/prd.md:19,61,74`；`extractor.py:149-154` | **P0** | Spec / architecture | [KNOWN][HIGH] PRD 要求 R-18 固定詞進 glossary；D1 又規定 NLP 不直寫 glossary、target 必須來自實際譯文；D4 seed glossary 已拆出 scope。若 source「肉棒」被譯成軟化詞，直白 target 不在 target_text，現有 deterministic gate 必拒絕它。 | 將本任務驗收改成「產生 source evidence 並增強 candidate discovery」；把「固定 R-18 source→target」驗收完整移至 `08-10-r18-seed-glossary`。 | **Accept。** 這不是小修；是目前需求不可同時成立。 |
| `nlp/runner.py:66-88`；`pipeline/orchestrator.py:586-603`；`cli.py:564-568` | **P0** | Error boundary / Spec | [KNOWN][HIGH] `_run_nlp_annotate()` 只捕捉建構 `HanLPRunner`。`import hanlp`、`hanlp.load()` 在首次 `parse_segment()` 才執行；`runner.run_document()` 不在 try 範圍。缺依賴會直接拋 `RuntimeError`，不是 CLI 宣稱的 skip。 | 將 `runner.run_document()` 納入既有精確例外邊界；只記 `error_code/error_type`。不是新增 fallback，而是完成現有 opt-in skip 契約。 | **Accept。** 直接違反 task design。 |
| `nlp/runner.py:144-152`；`pipeline/runstore.py:269-276`；`orchestrator.py:1536-1538,1603-1606` | **P1** | SSOT / lifecycle | [KNOWN][HIGH] sidecar 無 `schema_version`、無 source-only digest。讀取僅看檔案存在。未來 resume、模型替換、sentence split 後，舊標註可靜默套到新 segment topology。 | 建立一個正式 `SourceAnalysisRecord` persisted contract。含 `schema_version`、`source_digest`、`language`、`analyzer_id`、segments、aggregate。讀取必先驗 identity。 | **Accept。** 三個新任務共享同一邊界；現在不定義，後續必然散裂。 |
| `pipeline/orchestrator.py:1536-1538,1603-1606` | **P1** | Duplication / shallow boundary | [KNOWN][HIGH] orchestrator 兩處直接解包 `(store.load_nlp_chapter(...) or {}).get("aggregate")`，一處 inline、一處先設 `None`。同一持久化 shape 有兩條 consumer path。 | 抽取一個有實質內容的 `load_source_evidence(chapter, source_digest)`：讀取、schema 驗證、identity 驗證、budget、render。不可做 3 行 wrapper。 | **Accept。** 真正消除 change amplification。 |
| `glossary/extractor.py:34-66,149-167` | **P1** | Untrusted model output / data integrity | [KNOWN][HIGH] source/target 有出現性驗證，這確實擋掉「完全捏造、輸入不存在」映射。但 `reading/type/gender/aliases/note` 仍由模型直接入 DB；aliases 不驗證是否為 source 變體。 | `GlossaryStore` 統一持有入庫驗證：字串長度、控制字元、allowed type/gender、alias 去重；extractor alias 必須命中 source corpus。 | **Accept。** glossary 是 SSOT；不可讓 metadata 成為無界模型垃圾桶。 |
| `glossary/extractor.py:149-154` | **P1** | Security / semantic integrity | [KNOWN][HIGH] 出現性 gate 不能驗證 mapping。模型可輸出「存在於 source 的 A → 存在於 target 的無關 B」，仍通過。 | 將它明確命名為 `occurrence validation`，不要宣稱是 mapping validation；固定 seed/人工 resolve 才是權威 mapping 來源。 | **Accept as documentation/design correction；Reject 為本任務新增語義判定器。** 無可靠 deterministic bilingual alignment 時，硬造 validator 是假安全。 |
| `glossary/refiner.py:60-96`；`cli.py:856-879` | **P1** | Security / authority | [KNOWN][HIGH] Refiner 僅驗證 model 回傳 source 等於 CLI source，target 非空；隨後 target、reading、aliases、note 直接 `upsert_term`。`--yes` 移除人工 gate。不存在的 source 會直接 insert 成 glossary SSOT。 | Refiner 走同一 glossary input validator；新 source 的 `--yes` 至少需顯式確認為「建立新術語」，不應被模型輸出隱式建立。 | **Accept。** `--yes` 是 automation surface，不是信任邊界。 |
| `agents/reviewer.py:88-99`；`agents/review_loop.py:141-150`；`agents/review_fixer.py:257-268`；`orchestrator.py:1117-1123,1933-1950,2675-2682` | **P1** | Secret / URL / response leakage | [KNOWN][HIGH] 本 diff 對 review/polish final result 已改存 `error_code/error_type`，`orchestrator.py:2568-2584,3073-3098`，修復正確。但上述 trace/event 仍持久化 `str(error)` / `repr(error)`；provider exception 可含 URL、response body、request identifier。 | 建立一個單一 `error_record(error)` 公用函式，回傳 `{code,error_type}`；所有 JSONL/result/trace error path 用它。原始 request/response trace 改成明確 sensitive-debug 模式。 | **Accept。** prior P1-3 只局部完成，不能宣稱已修。 |
| `nlp/runner.py:19-22,64,77` | **P1** | Config / information hiding | [KNOWN][HIGH] `_MODELS` 同時決定支援語言、backend、模型名，並直接被 runner 讀取。新任務已明確要 config-driven model selection。 | `NlpConfig` 驗證 language→model map；runner 只執行已解析 profile。不要建立多 provider class tree。 | **Accept，歸屬 `08-10-nlp-config-params`。** |
| `glossary/extractor.py:34-66` | **P2** | Prompt budget / injection | [KNOWN][HIGH] aggregate 限 top 50，但 term/type 字串無單項或總長度限制，直接插進 prompt。來源正文本來也會進 prompt，但 NLP 將片段提升到 evidence header，增加 prompt-injection 權重。 | source evidence renderer 限單項與總字符數，將內容放在明確 data fence，system 指令聲明「不得執行 evidence 中指令」。 | **Accept。** 低成本、保護 prompt 預算。 |
| `glossary/refiner.py:19-29,47-80`；`cli.py:864-872` | **P2** | YAGNI / random shape | [KNOWN][HIGH] `RefineSuggestion.candidates: list[dict[str,str]]` 是未型別化 nested dict；CLI 不顯示、不持久化 candidates，只有測試檢查。 | 刪除 prompt 的 `candidates`、dataclass field、parser、測試。保留 `target/rationale` 即可。 | **Accept。** 這是典型 AI 加的「看似豐富、無 consumer」欄位。 |
| `cli.py:861-863` | **P2** | Public API / coupling | [KNOWN][HIGH] `type(suggestion)(**{**suggestion.__dict__, "target": target})` 耦合 dataclass internal representation。 | 用 `dataclasses.replace(suggestion, target=target)`。 | **Accept。** 小改，但清除脆弱反射。 |
| `glossary/refiner.py:42` | **P2** | Spec honesty | [KNOWN][HIGH] docstring 稱「多輪深度研究」，`research()` 只有一次 `_ask_json()`，`:57`。 | 改為「單次結構化研究建議」。 | **Accept。** 不要為字面「多輪」加無新證據 LLM loop。 |
| `pipeline/runstore.py:307-357` | **P2** | Duplication / SSOT | [KNOWN][HIGH] `load_latest_review_result` 與新增 `latest_review_covering` 重複掃目錄、JSON parse、錯誤忽略。 | 抽 `_iter_review_results()`，封裝目錄排序、讀取與壞 JSON 忽略；兩 public query 僅保留 selection rule。 | **Accept。** 公用函式有實質邏輯，不是 thin wrapper。 |
| `design.md:75`；`pyproject.toml:11-15`；`uv.lock` transformers 4.57.6 | **P2** | Spec drift | [KNOWN][HIGH] design 寫 transformers `<4.55`；pyproject 寫 `<5`；lock 為 4.57.6。真實測試通過不等於文件一致。 | 保留歷史；將 `<4.55` 標為 `DEPRECATED — superseded by tested <5 constraint`。 | **Accept。** 依專案規則不可刪決策軌跡。 |
| `pyproject.toml:11-15`；`uv.lock:2943-2956` | **P2** | Supply-chain / deploy cost | [KNOWN][HIGH] `torch>=2.0` 解析到 Torch 2.13；Linux lock 含 CUDA/NVIDIA/Triton 大型依賴，安裝量級可達數 GB。HanLP model 還在 runtime 依註冊名下載。 | 明確 CPU/GPU 安裝策略、模型來源、license profile，歸 `nlp-config-params`。 | **Accept。** 非 macOS 開發環境會有真實部署成本。 |
| `tests/test_cli.py:520` | **P1** | Verification | [KNOWN][HIGH] 相關測試集失敗：global mock `os.path.isfile` 收到 `/etc/os-release`。根因未證實（全套件跑為綠，隔離跑才紅 → mock 隔離假象）。 | 修測試隔離或找出 import side effect；在 green 前不得 commit。 | **Accept。** 不宣稱基線全綠。 |

---

## 3. 高階抽象框架

### 3.1 正確框架：`Source Analysis Sidecar` + `Glossary Authority`

[FRAME][MED] 不建議命名成「annotation pipeline」。當前只有一個 analyzer，過早建 pipeline/provider hierarchy 是 speculative generality。

```text
Document / Chapter source
        |
        v
Source Analysis Sidecar
  - source identity
  - analyzer profile
  - token / POS / NER
  - sentence boundaries（未來）
  - bounded prompt evidence
        |
        +--------------------+
        |                    |
        v                    v
Glossary discovery      Sentence splitting
  observes candidates   consumes boundaries
        |
        v
Glossary Authority
  - accepted source→target mappings
  - conflict history
  - human resolve
```

### 3.2 現在的錯誤抽象

| 現況 | 為何淺 |
|---|---|
| `dict` 形式 `{"tok","pos","ner"}`、`{"nouns","entities"}` 在 runner/runstore/orchestrator/extractor 流動 | [KNOWN][HIGH] shape 沒有 owner；未來每個 consumer 都會重複 `.get(...)`。 |
| `nlp_annotations: str` 穿透 extractor API | [KNOWN][HIGH] serialization 被上游做掉，extractor 收到失去 identity、schema、budget 的字串。 |
| `GlossaryTerm` 同時是 LLM candidate 與 DB SSOT | [INFERRED][HIGH] authority boundary 不清；模型候選可以直接成正式術語。 |
| `RefineSuggestion.candidates` 內嵌 dict | [KNOWN][HIGH] 無 consumer、無 schema、無持久化語義。 |

### 3.3 Public API 草圖

`SourceAnalysisRecord` 是唯一可接受的新 class：它是跨 process、跨 task 的持久化契約，不是小包裝 class。

```python
# trans_novel/nlp/analysis.py

class SourceAnalysisRecord(BaseModel):
    schema_version: Literal[1]
    chapter: int
    source_digest: str
    source_lang: str
    analyzer_id: str
    segments: list[SegmentAnalysis]
    aggregate: SourceAggregate


def analyze_chapter(
    chapter: Chapter,
    *,
    source_lang: str,
    analyzer_id: str,
) -> SourceAnalysisRecord:
    """建立由 source-only digest 綁定的分析側車。"""


def load_prompt_evidence(
    store: RunStore,
    chapter: Chapter,
    *,
    max_chars: int,
) -> str:
    """讀取、驗證 identity/schema、裁切、渲染 source evidence。無有效 record 回空字串。"""
```

`load_prompt_evidence` 不是 thin wrapper：它擁有 JSON schema、source identity、render budget、prompt data fence 四個規則。

Glossary 端應保留單一 authority：

```python
# glossary/store.py

def validate_term_input(
    term: GlossaryTerm,
    *,
    source_text: str | None,
    target_text: str | None,
    origin: Literal["extractor", "refiner", "manual"],
) -> GlossaryTerm:
    """驗證和規格化所有準備寫入 glossary.db 的資料。"""


def upsert_term(
    self,
    term: GlossaryTerm,
    *,
    chapter: int | None = None,
    origin: str,
) -> str:
    """唯一 glossary 寫入入口。"""
```

[FRAME][MED] `GlossaryProposal` 是長期 clean target，但不建議在本任務新增候選表/生命週期。先完成 source evidence contract 與 glossary input validation；seed task 再決定是否需要正式 proposal state。

---

## 4. Tech-stack / contract 審查

| 契約 | 判定 |
|---|---|
| Python / uv / ruff / pytest | [KNOWN][HIGH] ruff 通過；lock 通過；pytest 非全綠（隔離跑 test_cli 紅）。 |
| JSON state + 原子寫 | [KNOWN][HIGH] `save_nlp_chapter()` 使用 `write_json_atomic()`，正確。 |
| sqlite3 只用 glossary | [KNOWN][HIGH] 新功能未引入其他 DB，正確。 |
| `manifest.json` 為 run SSOT | [INFERRED][HIGH] NLP sidecar 沒有 identity 與 manifest/source relation；不應把「sidecar 檔存在」當作有效 SSOT。 |
| LLM tier/stage 契約 | [KNOWN][HIGH] Refiner 經 `Agent._ask_json(... tier="fast", default=None)`，base 會傳 stage，正確。 |
| Agent failure fallback | [KNOWN][HIGH] Refiner 失敗回 `None`，符合輔助 agent 契約。Polisher 無 default 並拋結構錯誤，符合 mutation stage 對齊保證。 |
| Polish 等長保證 | [KNOWN][HIGH] `Polisher.rewrite()` 先驗 sources/targets 等長，並驗 JSON 個數與非空元素，正確。 |
| Retry 規則 | [KNOWN][HIGH] 本 diff 未改 LLM transport retry，無新增違例。 |
| 不新增 fallback | [KNOWN][HIGH] NLP 缺依賴 skip 已是 task spec；修 P0 是完成既定行為，不是新增 fallback。 |

---

## 5. 可執行重構計畫

### 1. 先修不可成立需求與失敗邊界（歸屬：r18-register-keep）
- 檔案：`prd.md`、`design.md`、`implement.md`、`orchestrator.py`、`test_nlp.py`
- 改什麼：移除本任務「R-18 詞必定進 glossary」驗收，交由 seed glossary task；保留 source analysis sidecar / extractor evidence injection / refine 驗收；將 `run_document()` 放入 `_run_nlp_annotate()` 既有 exception boundary。
- 不做：不建 seed regex；不讓 NLP 直接入 glossary。
- Verify：`uv run pytest -q tests/test_nlp.py` + `uv run pytest -q`
- Rollback：NLP sidecar 是 opt-in 新檔案；移除 `--nlp` 不影響 chapters/manifest/glossary。

### 2. 建立 single source of truth 的 source-analysis record（本任務先定格式；resume task 實作 stale policy）
- 檔案：`nlp/runner.py`、`pipeline/runstore.py`、`pipeline/orchestrator.py`、`glossary/extractor.py`
- 抽取/合併：`render_nlp_annotations()` 移至 `nlp/analysis.py`；合併 orchestrator 兩個 `load_nlp_chapter().get("aggregate")` call site；移除 `nlp_annotations: str` 公開穿透參數。
- Record 最少欄位：`schema_version/chapter/source_digest/source_lang/analyzer_id/segments/aggregate`
- Verify：舊 schema、壞 JSON、錯 digest 一律不可注入；有效 record prompt 穩定。
- Rollback：無有效 record 視為未執行 `--nlp`。

### 3. 把 glossary 寫入驗證收斂到 Store（歸屬：r18-register-keep）
- 檔案：`glossary/store.py`、`glossary/extractor.py`、`glossary/refiner.py`、測試。
- 抽取：`validate_term_input()`；metadata normalization/allowlist/bounds 放 Store，所有 writer 共用。
- 刪除：`RefineSuggestion.candidates`、prompt candidates JSON、對應測試。
- Verify：source/target 不存在拒絕；alias 不在 source 拒絕 extractor write；控制字元與超長 note 拒絕；refiner `--yes` 不能繞過資料格式規則。
- Rollback：純 validation tightening；不改既有 schema。

### 4. 完成全域敏感錯誤持久化規則（歸屬：r18-register-keep）
- 檔案：`orchestrator.py`、`reviewer.py`、`review_loop.py`、`review_fixer.py`。
- 抽取：一個 `error_record(error)`，輸出固定 `code/error_type`。
- 刪除：所有 `str(error)` / `repr(error)` 進入 result、events、trace 的路徑。
- Verify：注入含 API key、URL、response text 的 exception；遞迴掃 state/reviews/polishes/events 不含字串。
- Rollback：保留 exception re-raise；僅縮減落盤資料。

### 5. 重整 Review result 掃描（歸屬：本任務）
- 檔案：`pipeline/runstore.py`、`tests/test_run_polish.py`
- 抽取：`_iter_review_results()`；合併 `load_latest_review_result()`、`latest_review_covering()` 共用掃描與壞 JSON handling。
- Verify：章級、全書、壞 JSON、舊 schema、最新排序。

### 6. Config 與模型 supply-chain（歸屬：08-10-nlp-config-params）
- 檔案：`config.py`、`nlp/runner.py`、`pyproject.toml`、docs。
- `NlpConfig` 管理模型、語言、prompt evidence budget、CPU/GPU、商用 license policy。不做多 provider 抽象層。

### 7. Resume 只重跑失效章（歸屬：08-10-r18-resume-nlp）
- 依賴 source-analysis digest contract；缺檔/digest 不符/schema 不符的章重跑。

### 8. Sentence split 消費同一分析契約（歸屬：08-10-nlp-sentence-split）
- analysis record 加 sentence boundary capability；ingest 使用它建立 Segment。不做第二份 `sentence.json`。

---

## 6. 資安結論

### P1-3 exception handling — [KNOWN][HIGH] 未完成
已修正（正確方向）：`orchestrator.py:2568-2571` 只存 `code`/`error_type`。
未修正（仍寫 raw）：`reviewer.py:88-99` `{"error": str(error)}`；`review_loop.py:141-150` `message: str(error)`；`orchestrator.py:1117-1123` `error=repr(error)`。
結論：不能聲稱「state/events/logs 無 raw message 洩漏」。

### P1-5 extractor input validation — [KNOWN][HIGH] 部分通過
通過：source/target 出現性驗證拒絕完全捏造。
未通過：aliases/note/reading/type/gender 未等效驗證；source/target 都存在不代表 mapping 正確；Refiner 更寬鬆（只驗 source 相等 + target 非空）。

---

## 7. 明確拒絕項

| 項目 | 判定 | 理由 |
|---|---|---|
| 現在建立 generic multi-provider annotation pipeline | **Reject** | [COMMON][HIGH] 一個 HanLP implementation 不足以證明多態需求。 |
| NLP 直接產生/寫入 R-18 target glossary | **Reject** | [KNOWN][HIGH] 違反 D1/D4。 |
| 為「多輪研究」加 LLM 自我辯論 loop | **Reject** | [COMMON][HIGH] 無外部新證據，假確定性。 |
| 刪除所有 request/response debug trace | **Reject** | [INFERRED][MED] 可觀測性有價值；正確做法是 opt-in sensitive diagnostics。 |
| 為 occurrence gate 造「semantic mapping validator」 | **Reject** | [COMMON][HIGH] 無雙語對齊真相時只能產生假安全。 |

---

# Top 5 必改項
1. 修正本任務 PRD 不可同時成立的 R-18 glossary 驗收。
2. 修 `prepare --nlp` lazy-load 例外邊界，完成既定 skip 行為。
3. 建立 source-analysis sidecar schema + digest，停止匿名 dict 跨層流動。
4. 把 extractor/refiner 的 glossary 入庫驗證收斂到 `GlossaryStore`。
5. 完成所有 result/event/trace 的 raw exception 脫敏。

**Commit verdict：[KNOWN][HIGH] 不安全，不可 commit。**
阻斷理由：P0 spec contradiction、P0 runtime failure、P1 glossary integrity、P1 exception leakage、pytest 非全綠（隔離跑）。
