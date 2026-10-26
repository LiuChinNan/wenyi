# Database Guidelines

> 数据库与持久化约定。

---

## Overview

**本项目没有 ORM，没有 Postgres，没有迁移框架。**

数据持久化分为三层：

1. **术语库**：`sqlite3` 标准库，每个书籍一个 `glossary.db` (`glossary/store.py`)
2. **运行态状态**：JSON 文件落盘 (`pipeline/runstore.py` 的 `RunStore`)
3. **regional 参考库（可选）**：单一 `state/regional_reference.db`，
   `regional/store.py`，pair-aware lean schema；见 `regional-injection.md`

前两者为**单进程/单用户 CLI** 设计，无连接池、无迁移、无 Alembic/Prisma 等外部依赖。
regional 参考库同样是本机 sqlite，可由 `trans-novel regional-build` 重建
`zh->zh_TW` pair；curated `ja->zh_TW` 不会被清除。

```python
# glossary/store.py:204-214
class GlossaryStore:
    def __init__(self, db_path: str):
        self.db_path = db_path
        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA busy_timeout = 5000")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.executescript(_SCHEMA)
        self.conn.commit()
```

---

## Connection & Schema

### sqlite3 标准库用法

- 直接 `sqlite3.connect(db_path)`，`row_factory = sqlite3.Row` (`glossary/store.py:208-209`)
- WAL 模式 + 5s busy_timeout 防锁 (`glossary/store.py:211-212`)
- schema 在 `__init__` 用 `executescript` 内联创建，**无迁移文件** (`glossary/store.py:213`)

```python
# glossary/store.py:61-92 — schema 内联定义
_CREATE_GLOSSARY_TABLE = """
CREATE TABLE IF NOT EXISTS glossary (
    source        TEXT PRIMARY KEY,
    target        TEXT NOT NULL,
    reading       TEXT,
    type          TEXT,
    gender        TEXT,
    aliases       TEXT,
    first_chapter INTEGER,
    note          TEXT,
    status        TEXT DEFAULT 'ok',
    updated_at    REAL
)
"""
```

### 术语类型：中文常量

术语类型使用**中文字符串常量**，不是枚举 (`glossary/store.py:23-28`)：

```python
TYPE_PERSON = "人物"
TYPE_TERM = "术语"
TYPE_APPELLATION = "称谓"
TYPE_HONORIFIC = "敬称"
TYPE_SPEECH = "口癖"
TYPE_FIXED_EXPR = "固定表达"
```

### 只读快照读取

Review 阶段需只读读取术语库，`load_terms_readonly` 把 DB+WAL 复制到临时目录后再查询，避免污染正式状态目录 (`glossary/store.py:220-266`)。

---

## Query Patterns

### 参数化查询

所有查询使用 `?` 占位符，**禁止字符串拼接 SQL** (`glossary/store.py:271`)：

```python
# glossary/store.py:271
row = self.conn.execute("SELECT * FROM glossary WHERE source = ?", (source,)).fetchone()
```

### 事务处理

写操作用 `BEGIN IMMEDIATE` + `commit`/`rollback`，在 `finally` 中回滚 (`glossary/store.py:282-334`)：

```python
# glossary/store.py:280-334
try:
    self.conn.execute("BEGIN IMMEDIATE")
    existing = self.get_term(term.source)
    ...
    self.conn.commit()
    return result
except Exception:
    self.conn.rollback()
    raise
```

### 冲突记录

同 `source` 出现不同 `target` 时，保留当前译法并记录候选到 `term_conflicts` 表，等待人工裁决 (`glossary/store.py:322-329`)。

---

## JSON State Persistence (RunStore)

运行态状态（manifest、章节、上下文、分析）全部通过 JSON 原子写入 (`pipeline/runstore.py:132-138`)：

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

### 跨进程锁

`RunStore.lock()` 用 `fcntl`（Unix）/`msvcrt`（Windows）串行化单书操作 (`pipeline/runstore.py:52-78`)：

```python
# pipeline/runstore.py:72-78
import fcntl
fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
try:
    yield
finally:
    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
```

### 断点续跑

`manifest.json` 中每个章节有 `status` 字段（`STATUS_PENDING`/`STATUS_DONE`），`pending_chapters()` 返回未完成章节 (`pipeline/runstore.py:187-199`)。

### Stage 共用基底 `StageRun`（runstore.py）

`ReviewRunStore` 与 `PolishRunStore` 共用 `runstore.py` 的 `StageRun` 基底（目录命名、原子 JSON、events、usage、result status 骨架）。**run 目录命名用 `prefix-root` stamp**（如 `review-<ts>` / `polish-<ts>`），避免复数拼写 bug（`polishs` 错字曾出现）：

```python
# pipeline/runstore.py — StageRun.__init__ 命名
candidate = os.path.join(root, f"{prefix}-{stamp}")
```

抽取规则：若共用基底改动既有 stage（review）的产物格式 → **停止泛化**，新 stage 独立小实作（复用 `_write_json` / event 模式），既有产物格式是硬边界。

### run 目录布局：`before/` + `after/`（mutation stage）

mutation stage（`polish`）覆写正文前把整章快照写入 `before/chapter.json`（回滚源，state/ gitignored → 快照即唯一回滚），覆写后写 `after/chapter.json` + result（status/error/digests）：

```
state/<book>/polishes/polish-<ts>/
├── before/chapter.json   # 覆写前整章（回滚源）
├── after/chapter.json    # 覆写后整章
├── result.json           # status / termination / summary / error / digests
├── events.jsonl
└── usage.json
```

- content digest：`content_digest(chapters)` 是单章与全书共同 SSOT；`RunStore.chapter_digest(ci)` 仅委托此函数。review record 的 `content_digests.subject`（章节）与 `content_digests.context`（全书）用于 review 管線的续跑/过期提示；**`review-apply` 的新鲜度闸已改逐段 `changes[].base_target`（2026-10-26），不得再用全书 digest 判定套用许可**（全书 digest 会因任意一段套用而整批失效）；polish 后前者不匹配 → stale 可侦测。
- **正文只在全部校验通过后写**：任何错误在覆写前抛出，run 标 failed、`result.json` 写 `error`。

---

## Naming Conventions

- 表名/列名：**snake_case**（`glossary`, `term_conflicts`, `source`, `target`, `reading`, `type`, `gender`, `aliases`, `status`）
- 术语类型常量：**中文字符串** (`glossary/store.py:23-28`)
- 状态常量：**SCREAMING_SNAKE** (`pipeline/runstore.py:28-29`)

```python
# pipeline/runstore.py:28-29
STATUS_PENDING = "pending"
STATUS_DONE = "done"
```

---

## Common Mistakes

- **引入 ORM 或迁移框架**：项目无 SQLAlchemy/Alembic/Prisma。引入后会破坏 `sqlite3` + JSON state 的简单模型，增加不必要的依赖。
- **字符串拼接 SQL**：所有查询必须用 `?` 占位符，否则 SQL 注入风险 (`glossary/store.py:271`)。
- **忽略事务回滚**：写操作必须 `try/except` + `rollback`，否则 `BEGIN IMMEDIATE` 后异常会留下半提交状态 (`glossary/store.py:332-334`)。
- **直接修改术语库文件**：Review 阶段只读快照通过 `load_terms_readonly` 复制临时文件 (`glossary/store.py:220-266`)，不应直接打开书籍 `glossary.db`。
- **在 JSON state 中存二进制或大对象**：state 目录仅存元数据 + 索引，输入缓存放在 `source/` 子目录 (`runstore.py:1-14`)。
- **run 目录复数拼写错误**：stage run 目录名用 `StageRun` 基底的 `prefix-root` stamp（`review-<ts>`/`polish-<ts>`），不要手写复数形式（`polishs` 错字曾导致目录不匹配）。
- **mutation stage 不写 before 快照**：覆写正文（`polish`）前必须把整章快照到 `before/chapter.json`（state/ gitignored → 快照即唯一回滚），否则无法回滚。

---

## Regional Reference DB（2026-10-24）

- 位置：`Config.regional.db_path`（預設 `state/regional_reference.db`），**全書共用**；
  與每書 `glossary.db` 分離，不寫回 glossary。
- Schema：`regional_terms(pair, source, target, domain)`，`PRIMARY KEY (pair, source, target)`；
  `PRAGMA user_version=1`。無 ORM、無 migration；改 schema 即 bump user_version／重建。
- 生命週期：`trans-novel regional-build` 重建 `zh->zh_TW`（DELETE 該 pair），
  保留 curated `ja->zh_TW`；runtime 只讀
  `rows_in(pair, text, limit)`，不修改 DB。
- 併發：WAL + `busy_timeout=5000`，與 glossary 同慣例；build 是單次 CLI 操作。
- 失敗語義：DB 缺失、版本不符、查詢錯誤 → 回空 list + warning；不讓 regional
  故障中斷翻譯。
- 詳細契約見 `regional-injection.md`。
