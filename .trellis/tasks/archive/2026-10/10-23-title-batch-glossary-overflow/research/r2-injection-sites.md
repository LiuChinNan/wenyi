# R2：其它全量 glossary 注入口风险评估

> 范围：仅评估，不在本任务改代码。两个站点都注入 `render_glossary(全表)`，
> 对本书（4018 术语，全表 render = 408,035 字符 ≈ 180k CJK tokens）会撞 180k 上限。
> 结论：**两个站点都应归入后续任务**（Go），本任务只修 `translation.py::translate_titles`。

## 站点 A：`agents/consistency.py:49`（`ConsistencyChecker.check`）

- 代码：`consistency.py:47-53` 单次 `complete_json`（tier=cheap），
  `user` = `render_glossary(glossary.terms_active())` + 各章摘要片段。
- 分批情况：**未分批**——一次 `check` 就把全表 glossary 塞进单个 prompt。
  `terms_active()` = 未 retired 全表（store.py:1007），对本书 = 4018 条，
  体量 ≈ 408,035 字符（实测）。
- 触发条件：`review_workflow.py:706` `run_consistency_qa` → `checker.check(store, glossary)`，
  由 `pipeline.consistency_qa` 开关（config.py:199 / config.yaml:67，**默认 false**）门控；
  另有 CLI `cli.py:3411` 直调。即：默认关闭时不触发；一旦开启即整表注入，
  对本书必撞 180k。
- 结论（Go/No-Go）：**GO（后续任务）**。
  建议后续任务：把全表替换为「命中该次 QA 扫描文本的子集」或分段扫描，
  与正文 `terms_in` 语义对齐；或把 consistency QA 拆成逐章/分批。
  注意 `consistency_qa` 默认关闭，故当前非阻塞，但一旦开启会复现同类 400。

## 站点 B：`pipeline/understanding.py:1060`（`_translate_titles`）

- 代码：`understanding.py:1060` 在批次循环外
  `glossary_text = prompts.render_glossary(glossary.terms_active())`，
  循环内 `prompts.render("title_translator_user", ..., glossary=glossary_text, ...)`。
  与 `translation.py` 修复前**完全同形的 bug**。
- 分批情况：标题批处理（`understanding.py:1048-1050`：≤40 项 / ≤4000 字符）
  只对标题文本分批，**glossary 全表在循环外渲染一次、注入每一批**——
  每批 prompt 的 glossary 部分恒为 408,035 字符 → 每批都撞 180k。
- 触发条件：`_translate_titles` 是「独立维护入口」（understanding.py:11 docstring），
  未接进主 orchestrator 主流程（grep 仅见自身定义，无外部调用者）。
  属低频维护路径，但触发时必现同样 400。
- 结论（Go/No-Go）：**GO（后续任务）**。
  直接复用 `translation.py` 同款修复：循环外快照 `glossary.all_terms()`，
  批内 `GlossaryStore.terms_in(terms, "\n".join(titles))` 取子集再 render。

## 汇总

| 站点 | 分批 | 触发 | 体量 | 建议 |
|---|---|---|---|---|
| consistency.py:49 | 未分批（单次 QA） | `consistency_qa`（默认关）| 全表 408k 字符 | 后续：命中子集 / 逐章拆批 |
| understanding.py:1060 | 仅标题文本分批，glossary 全表循环外注入每批 | 独立维护入口（非主流程）| 每批 408k 字符 | 后续：套用 translation.py 同款 terms_in 子集修复 |

**本任务边界**：只修 `translation.py::translate_titles`（主流程、已实测 40/40 章完成后失败的那条）。
其余两站列入后续任务，不在本次改代码。
