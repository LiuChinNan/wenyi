# 提示词模板约定（agents/prompts.py）

> 模块 `trans_novel/agents/prompts.py` 的 prompt 渲染约定与陷阱。
> 证据来源：`prompts.py:33-71`（常量化语用块）、`prompts.py:967-981`（`render()`）。

---

## 1. 渲染机制（契约）

`render(name: str, *, src: str = "ja", tgt: str = "zh", **kwargs) -> str`（`prompts.py:967`）：

- 取 `_DEFAULTS[name]`（`Template` 字符串），按 `src` 注入语言相关默认值，再 `tmpl.safe_substitute(**kwargs)`（`prompts.py:981`）。
- `render()` 已 `setdefault` 的占位（`prompts.py:971-980`，调用方可同名 kwarg 覆盖）：
  - `src_label` / `tgt_label` ← `langprofile.label(...)`（如 `ja→"日文"`、`zh_TW→"台灣繁體中文"`）
  - `lang_guidance` / `term_guidance` ← `langprofile.translate_guidance(src)` / `term_guidance(src)`
  - `punct_rule` ← `PUNCT_RULE`
  - `pragmatic` ← `PRAGMATIC_FAITHFULNESS`（语言无关，常驻）
  - `ja_pragmatic` ← `JA_PRAGMATIC if src == "ja" else ""`（**仅日文时非空**）
  - `review_evidence_tools` / `nlp_annotations` / `ner_instruction`

**新增常驻块**：定义模块常量 → 在 `render()` 里 `setdefault` → 模板里用 `$placeholder` 引用。
**新增语言条件块**（如仅日文）：`kwargs.setdefault("ja_xxx", JA_XXX if src == "ja" else "")`——
非目标语言注入空串，块即消失（见 `prompts.py:977`）。

---

## 2. 陷阱：safe_substitute 不递归（CRITICAL）

`Template.safe_substitute` 是**单遍**替换。任何被注入为占位**值**的常量，
若其内部仍含 `$src_label` / `$tgt_label` / 任意 `$placeholder`，
这些内层占位**不会被解析**，会以字面量残留进渲染结果。

#### Wrong
```python
JA_PRAGMATIC = "仅当源语言为 $src_label 时适用：..."   # 含 $src_label
# render():
kwargs.setdefault("ja_pragmatic", JA_PRAGMATIC)
# 渲染 ja 时输出里出现字面 "$src_label"，未被替换
```

#### Correct
```python
# 常量内部用字面语言名（"日文"/"源语言"）或不含任何 $ 占位
JA_PRAGMATIC = "日语专属语用机制（仅当源语言为日文时适用）：..."   # prompts.py:56-71
# 若常量必须随语言变化：注入前用 langprofile.label(src) 预先解析成具体字符串，
# 或把 $src_label/$tgt_label 留在模板正文（由外层 setdefault 解析），不在常量内用占位。
```

**验证**：`render(name, src="ja")` 结果不得含裸 `$src_label`/`$tgt_label`/`$placeholder`；
写 render 冒烟测试断言无残留。

---

## 3. 约定：persona 身份句就地替换，勿前置

每个 persona system prompt 开头**恰好一句**身份句
（形如「你是一位…」「你是精通…」「你是守序中立陣營的回译译者…」）。

- **扩充身份**：在原有短语上**就地替换**（如 `認知語言學教授` →
  含 `$src_label`/`$tgt_label` 语用学、对比语言学、文学语感的扩展列表）。
- **禁止前置独立身份块**：曾尝试 PREPEND 一个 `$identity_preamble` 块，
  导致开头出现两段「你是一位…」（`dd42b9c` 引入，`f588117` 回退）。
  回退原因：persona 已有身份句，再前置会重复开头、破坏单句契约。

**验证**（每次改 persona 开头必跑）：
```python
markers = ["你是一位", "你是精通", "你是一位精通"]
t = render(name, src="ja")
assert sum(t.count(m) for m in markers) == 1   # 恰好一句身份句（回译者用「你是守序…」另算）
assert "$identity_preamble" not in t
assert "認知語言學教授" not in t               # 旧短语已清
```

---

## 4. 验收矩阵

| 条件 | 期望 | 测试点 |
|------|------|--------|
| `render(name, src="ja")` | 含 `現代日文語用學`、语用保真块、`敵（とも）`（JA 标记） | 直接断言子串 |
| `render(name, src="en")` | **不含** JA 专属标记（`敵（とも）`/`マンション`/`義理チョコ`） | `ja_pragmatic==""` 生效 |
| 任意 persona `src="ja"` | 身份句恰好 1 句；无 `$src_label`/`$tgt_label` 残留 | 见 §3 |
| 输出 JSON 契约不变 | translator `{"translations":[...]}`、polisher `{"polished":[...]}` 等 | 回归既有契约 |

---

## 5. 关联

- 语言标签/指南来源：`trans_novel/agents/langprofile.py`（`label` / `translate_guidance` / `term_guidance`）。
- 输出截断/JSON 修复：`error-handling.md`；
  LLM 输出保护（除 glossary SSOT 键外不得因长度丢弃）：`llm-output-preservation.md`。
