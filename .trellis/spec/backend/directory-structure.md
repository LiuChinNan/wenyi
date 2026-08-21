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
| `nlp/` | NLP 标注（HanLP MTL 模型）+ **v12 corrections.json / refine** | `runner.py`（`HanLPRunner`，`_PIPE_CACHE`），`errors.py`；v12：`ledger.py`（corrections SSOT：load/upsert/refined/projection）、`refine.py`（`PosNerRefiner` + `apply_fixes` + `apply_pos_ner_overlay` 纯函数） |
| `pipeline/` | 全流程编排与状态 | `orchestrator.py`（~3072 行），`runstore.py`（`RunStore`） |
| `assemble/` | 成稿输出 | `writer.py`（EPUB/HTML/PDF 导出） |
| `postprocess/` | 确定性标点规范化 | `punct.py` |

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
- **EPUB 邏輯切章（`ingest/epub_chapters.py`，2026-08-21 補）**：`TopLevelTocStrategy`
  預設只取 `depth == 0` 可定位節點切章。**當 depth-0 層恰有單一節點（典型合併版
  EPUB「書名/封面」包裝，其下為 `書名→卷→章` 三層）時，自動下探到
  `boundary_position` 為整數的最深層切章**，避免整書被切單章。觸發嚴格限定
  depth-0 恰 1 節點；多節點 PART/Section 書維持最高層切章，不誤傷損壞 fragment
  的正常書。策略名 `top-level-toc` 不變（`meta.epub_split_strategy` 向後相容）。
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
analysis.json         全书风格分析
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
