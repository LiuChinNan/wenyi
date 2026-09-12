# Directory Structure

> 后端代码在本项目中的组织方式。

---

## Overview

Wenyi 是一个**单包 Python CLI** 项目（`trans_novel/`），**不是 Node/前端项目**。构建方式为 hatchling wheel，入口为 Typer + Rich CLI。项目采用 **feature-first 分层** 结构：每个顶层目录代表一个业务领域/阶段，内部按职责扁平化排列。

本项目不使用 `src/` 布局；包根即 `trans_novel/`。

```bash
trans_novel/
├── __init__.py
├── __main__.py          # PyInstaller 打包入口
├── cli.py               # Typer + Rich CLI 主入口
├── config.py            # pydantic 配置模型
├── ingest/              # 格式读取 (epub/pdf/fb2/html/text)
├── llm/                 # LLM provider 抽象 + 重试
├── agents/              # 翻译/审校/术语等 Agent
├── glossary/            # 术语库 (SQLite)
├── nlp/                 # NLP 标注（HanLP runner + v9 correction ledger/refine）
├── pipeline/            # 编排 + 状态持久化
├── assemble/            # EPUB/HTML/PDF 输出
└── postprocess/         # 标点规范化
```

入口与配置：

- 包入口声明：`trans_novel = "trans_novel.cli:main"` (`pyproject.toml:52`)
- 构建后端：`hatchling` + `hatch-vcs` 自动版本 (`pyproject.toml:54-59`)
- CLI 自动创建默认配置文件：`Config.create_default_file(config_path)` (`cli.py:92`)

---

## Directory Layout

### 顶层分层 (feature-first)

| 目录 | 职责 | 关键文件 |
|------|------|----------|
| `ingest/` | 输入格式解析与预处理 | `models.py`（`Document→Chapter→Segment`），`segmenter.py`，`errors.py` |
| `llm/` | provider 抽象、重试、用量 | `base.py`（`LLMClient` ABC），`factory.py`（`build_client`），`retrying.py` |
| `agents/` | 各类翻译/审校 Agent | `base.py`（`Agent` 基类），`translator.py`，`reviewer.py` |
| `glossary/` | 术语抽取/存储 | `store.py`（`GlossaryStore`，SQLite） |
| `nlp/` | NLP 标注（HanLP MTL 模型）+ **v12 corrections.json / refine** + **nlp-util 命令逻辑 SSOT** | `runner.py`（`HanLPRunner`，`_PIPE_CACHE`），`errors.py`；v12：`ledger.py`（corrections SSOT：load/upsert/refined/projection）、`refine.py`（`PosNerRefiner` + `apply_fixes` + `apply_pos_ner_overlay` 纯函数）；**2026-09-12**：`util.py`（nlp-util/nlp-grep/nlp-fix 命令渲染/扫描/锚点/occurrence 逻辑 SSOT，自 cli.py 搬遷） |
| `pipeline/` | 全流程编排与状态 | `orchestrator.py`（~501 行，薄协调器），`runstore.py`（`RunStore`）；领域服务：`preparation.py`（NLP 标注/词汇证据）、`translation.py`（`TranslationService` + `nlp_digest_map`）、`review_workflow.py`（`ReviewService`）、`understanding.py`（`UnderstandingService`）、`annotations.py`（`AnnotationService`）、`finalization.py`（`AssemblyService`/`ReportService`）、`runtime.py`（`PipelineRuntime`） |
| `assemble/` | 成稿输出 | `writer.py`（EPUB/HTML/PDF 导出） |
| `postprocess/` | 确定性标点规范化 | `punct.py` |

### Scenario: nlp/util.py 命令邏輯 SSOT（nlp-util / nlp-grep / nlp-fix，2026-09-12 nlp-refactor）

#### 1. Scope / Trigger
- **Trigger**：原 NLP 命令邏輯內嵌於 `cli.py`（渲染/掃描/錨點/occurrence 共 8 個 `_nlp_*` 輔助 + 命令編排），搬遷至 `trans_novel/nlp/util.py` 收攏為 **SSOT**；`cli.py` 的 NLP 命令削為純 Typer wrapper。
- **範圍**：`nlp-util`（`nlp_util_scan` 編排）、`nlp-grep`（`print_occurrences`）、`nlp-fix`（`anchor_exists` + `print_occurrences`）。
- **設計決策**：邏輯歸 `nlp/` 領域包（與 `nlp/grep.py`、`nlp/ledger.py` 同包）；`cli.py` 只留 Typer 簽名 + 參數校驗 + 調用 `nlp.util`。

#### 2. Signatures
`trans_novel/nlp/util.py`（`__all__` 12 符號）：
- `pad_display(text: str, width: int) -> str` — EAW 感知 padding（寬字元 2 格 / 窄 1 格，經 rich `cell_len`）
- `segment_search_text(seg: dict) -> str | None` — 段級檢索空間（`"".join(sentences)`；缺 sentences 回退 tok join；皆無回 None）
- `tok_offsets(tok: list[str]) -> list[tuple[int, int]]` — tok 串接偏移表（空 tok 佔 `[k, k)`）
- `find_ranges(text: str, pattern: str) -> list[tuple[int, int]]` — pattern 重疊命中範圍
- `ranges_to_tok_indices(ranges, offsets) -> set[int]` — 命中字元範圍 → 覆蓋的 tok index 集合
- `get_cached_translation(store, ch_num, seg_idx, cache) -> str | None` — 章檔 index→target 快取（缺章檔回 None）
- `print_hit_segment(ch, seg, hit_toks, before, after, translation=None) -> bool` — 對齊渲染命中段（EAW padding + 命中反白）
- `render_occurrence(n, ch, seg_index, occurrence, surface, tok, pos, hit_toks, before, after, translation=None) -> bool` — 渲染單一 occurrence 塊
- `nlp_util_scan(store, grep=None, pos=None, chapter=None, before=2, after=2, skip_reviewed=False) -> None` — nlp-util 命令編排
- `anchor_exists(store, ch, seg, occ, term) -> bool` — 校驗 `--idx` 錨點在 sidecar 實際存在
- `load_sidecar_seg(store, ch, cache) -> dict[int, dict]` — 載入章 NLP sidecar segments（按章快取）
- `print_occurrences(occurrences, store, term, before, after) -> None` — 列 occurrence 位點（複用 `render_occurrence`）

`cli.py` 命令簽名不變（`nlp_util` / `nlp_grep` / `nlp_fix_*`），內部改調 `nlp.util`：
- `nlp_util` → `util.nlp_util_scan(store, grep, pos, chapter, before, after, skip_reviewed)`
- `nlp_grep` → `util.print_occurrences(occurrences, store, term, 3, 3)`
- `nlp_fix_fix` → `util.anchor_exists(store, ch, seg, occ, term)` + `util.print_occurrences(occurrences, store, term, before, after)`

#### 3. Contracts
- `nlp/util.py` 是 NLP 命令顯示/掃描/錨點邏輯的**唯一真相（SSOT）**；`cli.py` 僅 Typer 簽名 + 校驗 + 委派。
- **渲染契約**：`print_hit_segment` / `render_occurrence` 輸出必須與原 `cli.py` 實作 **byte-identical**（EAW 對齊 + 命中反白 + 譯文行）。
- **索引格式**：occurrence 位點統一 `ch:seg:occ`（冒號分隔），可直接貼進 `--idx`。
- **退化行為**：sidecar 缺失 / 無 tok / 無命中 → 退化為 snippet 行（不崩）。

#### 4. Validation & Error Matrix
- `segment_search_text`：缺 `sentences` 且缺 `tok` → 回 None（該段跳過）。
- `get_cached_translation`：缺章檔 / JSON 畸形 / 段缺失 / 空 target → 回 None（常態靜默跳過，不報錯）。
- `anchor_exists`：sidecar 缺失 / segment 索引不存在 / 段內 term 出現次數 < occ → 回 False（早退，不寫 term、不 keep=1）。
- `find_ranges`：空 pattern 已由命令層拒絕；重疊偵測（`start = idx + 1`）。

#### 5. Good/Base/Bad Cases
- Good：`nlp-util --grep 大海渡` 命中多段 → 每段渲染 tok/pos/譯文行（byte-identical）。
- Base：`nlp-grep` 列 occurrence 位點，sidecar 缺失段退化 snippet 行。
- Bad：`--idx` 指向不存在錨點 → `anchor_exists` 回 False，早退不寫。

#### 6. Tests Required
- `tests/test_nlp_util.py`（38 個 seam 測試，TDD red→green）：
  - `pad_display` EAW 對齊斷言
  - `segment_search_text` 三態（sentences / tok / None）
  - `tok_offsets` 空 tok 佔 `[k, k)`
  - `find_ranges` 重疊命中
  - `ranges_to_tok_indices` 跨 tok 邊界
  - `get_cached_translation` 缺章檔回 None
  - `print_hit_segment` / `render_occurrence` byte-identical 渲染
  - `nlp_util_scan` 編排（grep / pos / skip_reviewed）
  - `anchor_exists` 三態（存在 / 缺 sidecar / occ 越界）
  - `print_occurrences` 退化 snippet
- 全量 NLP 回歸（13 檔）：`tests/test_nlp_util.py test_nlp.py test_nlp_real.py test_nlp_fix_canonical.py test_nlp_fix_io.py test_nlp_surface.py test_nlp_digest.py test_ner_csv.py test_ner_blacklist.py test_corrections.py test_refine.py test_translator_nlp.py test_annotations.py test_cli.py`。

#### 7. Wrong vs Correct
##### Wrong（邏輯散在 cli.py，渲染與掃描邏輯內嵌、難單測）
```python
# cli.py 內嵌 _nlp_pad_display / _nlp_segment_search_text ...
def nlp_util(...):
    # 直接內嵌掃描 + 渲染邏輯
```
##### Correct（邏輯收攏 nlp/util.py，cli.py 純 wrapper）
```python
# cli.py
def nlp_util(...):
    ...
    util.nlp_util_scan(store, grep=grep, pos=pos, chapter=chapter,
                        before=before, after=after, skip_reviewed=skip_reviewed)
```
- **Why**：`nlp/util.py` 為 SSOT（與 `nlp/grep.py`、`nlp/ledger.py` 同包）；`cli.py` 削薄，邏輯可單測（`test_nlp_util.py`），渲染 byte-identical。

### 排版線索契約（L0-L5，重排願景）

> **SSOT**：見 [排版線索分層與全文重排契約](./layout-clues-reflow.md)（2026-08-13 [定]，
> 附主上原話 + 實證 + 否決軌跡）。本節只記欄位與跨層邊界。

- **Segment 欄位契約（2026-08-13 補，原 spec 零記載）**：`ingest/models.py`
  `Document→Chapter→Segment` 的 `index/source/kind/anchor/resource_href`——
  消費端一律以 **`index` 值 + `anchor`/`resource_href` 定位**，禁用數組位置
  （sidecar 含空段時位置會偏移，見 flow-diagrams.md T05 同構契約）。
  - `index`：章內段序（原始值，同構配對鍵）
  - `source`：段源文（排版線索第一持有層，動它 = `source_digest` 變 → 全書重譯）
  - `kind`：段種類（正文/章節標題等，重排 L0 章節結構的判讀依據）
  - `anchor` / `resource_href`：回填/重排定位錨點
- **EPUB 邏輯切章（`ingest/epub_chapters.py`，2026-08-21 補）**：跨層契約——切章結果
  `Document.chapters` 直接被 pipeline 消費，改動需回歸 `tests/test_ingest.py`。

### Scenario: EPUB 巢狀 TOC 切章（depth-0 單書名下探）

#### 1. Scope / Trigger
- 合併版 EPUB（`書名→卷→章` 三層 NAV）若只取 depth-0 會切單章。`TopLevelTocStrategy`
  需在 depth-0 恰為單一書名包裝節點時下探到最深可定位層。

#### 2. Signatures
- `ChapterSplitStrategy.select(toc_entries: list[dict[str, Any]]) -> list[dict[str, Any]]`
- `TopLevelTocStrategy.select(...)` — 同介面；`name = "top-level-toc"`（不變，meta 相容）
- 私有 helper：`TopLevelTocStrategy._boundaries_at_depth(toc_entries, depth) -> list[...]`

#### 3. Contracts
- 輸入 `toc_entries` 每項含 `depth`（int）、`boundary_position`（int|absent）、
  `external`（bool）、`segment_anchor`（str|absent）。
- 選邊界條件：`depth == 目標層` 且 `not external` 且 `boundary_position` 為 int ≥ 0。
- 同 `boundary_position` 去重，優先保留有 `segment_anchor` 者。
- **下探觸發**：depth-0 可定位邊界數 == 1 **且** depth-0 總節點數 == 1
  （雙條件防損壞 fragment 的正常書誤判）。
- 下探目標 = `boundary_position` 為 int ≥ 0 的最大 `depth`；若 > 0 且該層有邊界則用之，
  否則維持 depth-0 結果。
- 產出：章邊界 list，供 `_logical_chapters` 切片為 `Chapter`；`meta.epub_split_strategy`
  仍為 `"top-level-toc"`。

#### 4. Validation & Error Matrix
- depth-0 可定位邊界數 ≥ 2 → 維持 depth-0（不觸發）。
- depth-0 == 1 但總節點數 > 1（fragment 損壞）→ 不觸發（防誤傷）。
- depth-0 == 1 且總節點數 == 1 → 下探最深層；最深層無邊界則回退 depth-0。

#### 5. Good/Base/Bad Cases
- Good：合併版 `_All.epub` → 21 章（來源分冊 8+13 一致）。
- Base：扁平書 / 兩層 PART/Section → 最高層切章不變。
- Bad：損壞 fragment 的正常書（depth-0 多節點）→ 不得誤觸下探。

#### 6. Tests Required
- `tests/test_ingest.py::TestEpubIngest`：
  - `test_single_top_level_title_descends_to_chapter_level`（三層樣本，章層切分）
  - `test_top_level_strategy_keeps_multiple_top_level_boundaries`（兩層不誤觸）
  - `TopLevelTocStrategy.select` 直接單測（單節點下探 / ≥2 不觸發）
- 樣本：`tests/sample_data.py::write_merged_nested_toc_epub`（三層 NAV）。

#### 7. Wrong vs Correct
#### Wrong（只判斷 depth-0 可定位數）
```python
if len(self._boundaries_at_depth(toc_entries, 0)) == 1:
    ...  # 誤傷：損壞 fragment 的正常書 depth-0 只剩 1 個可定位
```
#### Correct（雙條件：可定位數 + 總節點數都為 1）
```python
top = self._boundaries_at_depth(toc_entries, 0)
if len(top) == 1 and sum(1 for e in toc_entries if e.get("depth") == 0) == 1:
    ...  # 僅真正單一書名包裝節點觸發下探
```
- **assemble（`writer.py`）**：`\n`→`<br>` 機制已存在（`writer.py:480-487`
  `_append_text_with_breaks`），**只處理 `\n`、不辨識 `\u3000`**——重排 L2
  `<br/>` 重用此 `<br>` emitter，但**需專用規則把 `\u3000` 映射為換行/`<br>`**
  （見 layout-clues-reflow.md §4.1；非現有 writer 自動支援，勿假設 U+3000 會被
  渲染）。assemble = projection stage（把版本投射成產出）；重排渲染器是**新的
  projection stage**（只讀，不改 source）。
- **postprocess（`punct.py`）**：標點規範化**不得破壞 `"".join(sentences) == source`
  逐字元等價**（L2/L3 線索保留，見 layout-clues-reflow.md §4.2）。

运行时目录（gitignored）：

- `state/<book-slug>/` — JSON 状态 + `glossary.db` + `events.jsonl` (`runstore.py:1-14`)
- `output/` — 生成的书籍文件

### 运行态状态目录布局

`state/<book-slug>/` 内部结构由 `RunStore` 管理 (`runstore.py:1-14`)：

```
manifest.json         书籍元信息 + 各章状态
chapters/ch{n}.json   各章 (含 source/target Segment)
source/               输入预处理缓存
context.json          滚动上下文
analysis.json         全书风格分析（含 merged rich 角色圣经 + characters_digest/terms_digest + sampling_characters/sampling_terms）
character.json        逐章角色证据暂存（{"<ch_idx>": [ ... ]}，只当暂存，原子写）
term.json             逐章术语证据暂存（同上）
usage.json            累计 token 用量
glossary.db           术语库 + 译法冲突
report.json           QA 报告
events.jsonl          追加式事件日志
reviews/              全书 Review 记录
nlp/                  NLP 标注产物（per-book）
├── ch{n}.nlp.json    sidecar（V1 契约 [定]；**v12 = 只读 raw baseline，写入者仅 HanLP runner**）
└── corrections.json  corrections SSOT（v12 单档合一，POS+NER 带 kind；取代 v9 pos.json/ner.json）
```

> **v12 注意（2026-08-12，主上定案 A）**：`nlp/` 内文件分两类——
> `ch{n}.nlp.json` sidecar 是**只读 raw baseline**（HanLP runner 唯一写
> 入者，`prepare --nlp` / `prepare-nlp` 落盘；重跑 HanLP 即可再生，raw 非
> 资产）；`corrections.json` 是 **corrections SSOT（唯一真相）**，含
> revision/occurrences/confidence/refined（per-chapter provenance 带
> source_digest），**不可随意删除**（误套用 → 编辑 corrections → 重跑
> translate overlay 即恢复；主上续修 = 手改 corrections.json）。overlay
> （`apply_pos_ner_overlay`）是消费端（translate）即时纯函数，不落盘、不
> 写 sidecar。corrections 不触 `glossary.db`（SSOT 治理）。4 本真实书目前
> 均无 `nlp/`（仅 sample_ja 有旧格式档）——补跑语义见 T01。

---

## Module Organization

### Agent 模式

每个 Agent 继承 `Agent` 基类 (`agents/base.py:18`)，共享 `client` + `config` + `src/tgt` 语言属性。LLM 调用收敛到 `_ask_json` / `_ask_text` 两个方法，统一了"渲染 prompt → complete_json → 失败回退默认值"模式 (`agents/base.py:26-86`)。

```python
# agents/base.py:18-24
class Agent:
    def __init__(self, client: LLMClient, config: Config):
        self.client = client
        self.config = config
        self.src = config.source_lang
        self.tgt = config.target_lang
```

### LLM provider 抽象

所有 provider 实现 `LLMClient` ABC (`llm/base.py:19`)，通过 `build_client` 工厂构造 (`llm/factory.py`)。provider 名称校验失败抛出 `ValueError` (`llm/factory.py:44-48`)。

```python
# llm/factory.py:44-48
raise ValueError(
    f"未知 provider：{provider}"
    "（支持 deepseek / openai / openrouter / openai-compatible / "
    "ollama / vllm / gemini / fake）"
)
```

### 状态持久化

所有运行态状态通过 `RunStore` 落盘，**原子写入**采用"同目录临时文件 + `os.replace`")(`pipeline/runstore.py:132-138`)；跨进程串行化通过 `fcntl`/`msvcrt` 锁 (`pipeline/runstore.py:52-78`)；断点续跑通过 `manifest.json` 中章节状态 (`STATUS_PENDING`/`STATUS_DONE`)(`pipeline/runstore.py:28-29`, `187-199`)。

```python
# pipeline/runstore.py:132-138
@staticmethod
def _write_json(path: str, data) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)  # 原子替换，防写一半中断
```

---

## Naming Conventions

- **函数/变量**：`snake_case`
- **类/类型 (pydantic/frozen dataclass)**：`PascalCase`
- **常量**：`SCREAMING_SNAKE_CASE`（如 `STATUS_PENDING`, `TYPE_PERSON`）
- **私有成员**：单下划线前缀 `_`
- **模块级导出**：`__all__`
- **文件名**：`snake_case.py`
- **术语类型常量**：中文字符串字面量 (`glossary/store.py:23-28`)

```python
# glossary/store.py:23-28
TYPE_PERSON = "人物"
TYPE_TERM = "术语"
TYPE_APPELLATION = "称谓"
TYPE_HONORIFIC = "敬称"
TYPE_SPEECH = "口癖"
TYPE_FIXED_EXPR = "固定表达"
```

- **状态常量**：`STATUS_PENDING`/`STATUS_DONE` (`pipeline/runstore.py:28-29`)

---

## Examples

- **Agent 基类**：`trans_novel/agents/base.py` — `_ask_json`/`_ask_text` 默认回退模式
- **RunStore 原子写 + 锁**：`trans_novel/pipeline/runstore.py`
- **GlossaryStore**：`trans_novel/glossary/store.py` — SQLite schema + 中文常量
- **LLMClient ABC**：`trans_novel/llm/base.py` — `set_event_sink` 事件出口注入
- **CLI 入口**：`trans_novel/cli.py` — Typer + Rich + 自动配置创建

---

## Common Mistakes

- **引入 `src/` 布局**：本项目包根即 `trans_novel/`，不使用 `src/`。错误添加 `src/trans_novel/` 会破坏 hatchling 构建 (`pyproject.toml:61-62`)。
- **跨层直接导入私有成员**：Agent 不应直接访问 `llm/providers/*` 的内部实现，应通过 `LLMClient` 接口 (`llm/base.py:19`)。
- **在模块层配置 logging**：禁止调用 `logging.basicConfig`/`setLevel`/`addHandler`。真实可观测性走 Rich console + `events.jsonl` 事件日志，见 [Logging Guidelines](./logging-guidelines.md)。
- **手工管理运行态路径**：状态目录布局由 `RunStore` 属性方法管理 (`runstore.py:80-128`)，不应硬编码路径字符串。
