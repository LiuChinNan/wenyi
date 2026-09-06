# Quality Guidelines

> 代码质量标准。

---

## Overview

项目使用 **ruff** 作为 linter + formatter，**pytest** 作为测试框架，CI 在 `py3.10`/`py3.12` 矩阵上运行。所有提交前通过 **pre-commit** 钩子自动检查。

```toml
# pyproject.toml:38-46
[tool.ruff]
target-version = "py310"
line-length = 100

[tool.ruff.lint]
# E/W pycodestyle, F pyflakes, I import 排序
select = ["E", "W", "F", "I"]
# 超长行主要是中文 prompt 字面量，formatter 不会拆字符串
ignore = ["E501"]
```

---

## Linting Rules

### 选择的规则集

| 规则 | 说明 |
|------|------|
| `E` / `W` | pycodestyle 错误/警告 |
| `F` | pyflakes（未定义变量、未使用导入等） |
| `I` | import 排序 |

### 忽略的规则

- `E501`（行长度超标）**被忽略** — 超长行主要是中文 prompt 字面量，ruff formatter 不会拆字符串 (`pyproject.toml:45-46`)

### 行长度

- `line-length = 100` (`pyproject.toml:40`)
- 但 `E501` 被忽略，因此**中文 prompt 字面量可超长** — 不应随意添加换行破坏可读性

---

## Required Patterns

### `from __future__ import annotations`

**每份模块文件顶部** 都必须有 `from __future__ import annotations` (`llm/retrying.py:3`, `llm/json_parser.py:3`, `agents/base.py:8`)，以启用 PEP 604 语法 (`X | None`)。

```python
# llm/retrying.py:3
from __future__ import annotations
```

### 现代类型注解

使用 `X | None` 而非 `Optional[X]` / `Union[X, Y]` (`llm/base.py:25`, `llm/retrying.py:85`)：

```python
# llm/base.py:25
self._event_sink: EventSink | None = None

# llm/retrying.py:85
def _retry_override(error: Any) -> bool | None:
```

### `__all__` 导出

模块必须声明 `__all__` 明确导出接口 (`llm/retrying.py:283-290`)：

```python
# llm/retrying.py:283-290
__all__ = [
    "RetryReporter",
    "error_status_code",
    "is_retryable_provider_error",
    "provider_retry",
    "retry_reason",
    "wait_for_provider_retry",
]
```

### frozen dataclass

不可变结果类型使用 `@dataclass(frozen=True)` (`llm/json_parser.py:16`, `llm/retrying.py:187`)：

```python
# llm/json_parser.py:16-21
@dataclass(frozen=True)
class JsonParseResult:
    value: Any
    repaired: bool
```

### `# noqa: BLE001` 带理由

`except Exception`（broad-except）必须带 `# noqa: BLE001` 注释 + 理由 (`agents/base.py:85`, `llm/base.py:41`)：

```python
# agents/base.py:85
except Exception:  # noqa: BLE001 - 文本型辅助调用按契约回退默认值
    return default
```

### 命名约定

| 元素 | 约定 | 示例 |
|------|------|------|
| 函数/变量 | `snake_case` | `complete_json`, `log_event` |
| 类/类型 | `PascalCase` | `LLMClient`, `RunStore`, `JsonParseResult` |
| 常量 | `SCREAMING_SNAKE_CASE` | `STATUS_PENDING`, `TYPE_PERSON`, `_MAX_WAIT_SECONDS` |
| 私有成员 | `_` 前缀 | `_event_sink`, `_emit_event` |
| 文件名 | `snake_case.py` | `runstore.py`, `json_parser.py` |

---

## Testing Requirements

### 测试框架

- `pytest`，`testpaths = ["tests"]` (`pyproject.toml:48-49`)
- **离线运行**：tests 不依赖真实 LLM API，用 `tests/fake_llm.py` + `unittest.mock.patch` (`pyproject.toml:18` 注释)

### CI

```yaml
# .github/workflows/tests.yml — py3.10/3.12 矩阵
uv sync --locked --group dev
pytest -q
```

### pre-commit

```yaml
# .pre-commit-config.yaml
repos:
  - repo: https://github.com/astral-sh/ruff-pre-commit
    rev: v0.12.7
    hooks:
      - id: ruff-check
        args: [--fix]
      - id: ruff-format
```

---

## Code Review Checklist

- [ ] `from __future__ import annotations` 在文件顶部
- [ ] `X | None` 而非 `Optional[X]`
- [ ] `__all__` 声明导出接口
- [ ] `# noqa: BLE001` 带理由（如有 broad-except）
- [ ] 中文 docstring / 注释 / 用户可见字符串
- [ ] `file:line` 锚点正确可解析
- [ ] 不引入新依赖（检查 `pyproject.toml`）
- [ ] 原子写入 JSON 用 `os.replace` (`pipeline/runstore.py:138`)

---

## Common Mistakes

- **引入 `Optional`/`Union`**：使用 `X | None` (`llm/base.py:25`)。`Optional` 已过时。
- **忘写 `__future__ import annotations`**：会导致 `X | None` 在 py3.10 运行时报错 (`llm/retrying.py:3`)
- **在 `except Exception` 时省略 `# noqa: BLE001`**：ruff 会报 `BLE001` 错误 (`agents/base.py:85`)
- **英文 docstring**：项目约定**中文** docstring/注释/用户字符串 (`ingest/errors.py:1`, `llm/retrying.py:1`)
- **在 JSON state 写入时不用原子替换**：必须用 `tmp + os.replace` (`pipeline/runstore.py:138`)，否则写中断导致 state 文件损坏
- **引入新依赖**：检查 `pyproject.toml` 依赖列表 (`pyproject.toml:7-21`)，不得随意添加库
- **提交前不跑 pre-commit**：`ruff-check --fix` + `ruff-format` 是强制钩子 (`.pre-commit-config.yaml`)

### Common Mistake: 用本地 ruff 版本跑 format

**Symptom**：本地 `ruff format` 全綠，pre-commit / CI 仍報 format 漂移（2026-09-06 實證：本地 ruff 0.16 vs pinned 0.12.7 互不相容的格式化差分）。

**Cause**：ruff format 輸出隨版本變；以本地新版格式化的檔案，在 pinned 舊版下即漂移。

**Fix**：格式爭議以 pre-commit pinned 版本為準（`uvx ruff@0.12.7 format` 或直接跑 pre-commit）；本地高版本 ruff 只做 `check`，不用它寫 format。

**Prevention**：改動涉及格式化時，先看 `.pre-commit-config.yaml` 的 `rev` 再動手。

### Common Mistake: 用本地 ruff 版本跑 format

**Symptom**：本地 `ruff format` 全綠，pre-commit / CI 仍報 format 漂移（2026-09-06 實證：本地 ruff 0.16 vs pinned 0.12.7 互不相容的格式化差分）。

**Cause**：ruff format 輸出隨版本變；以本地新版格式化的檔案，在 pinned 舊版下即漂移。

**Fix**：格式爭議以 pre-commit pinned 版本為準（`uvx ruff@0.12.7 format` 或直接跑 pre-commit）；本地高版本 ruff 只做 `check`，不用它寫 format。

**Prevention**：改動涉及格式化時，先看 `.pre-commit-config.yaml` 的 `rev` 再動手。
