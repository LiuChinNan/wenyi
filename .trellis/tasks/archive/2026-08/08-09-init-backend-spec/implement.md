# Init backend AI guidelines — Implement

> goudi 落地版。MVP 收窄：只填 5 个文件 + index.md，不做 extra。

## 最小可行一步 (MVM)

填 `.trellis/spec/backend/` 5 个模板文件 + 更新 `index.md`。拒绝做：guides/ 新增、frontend 层、双语、结构重组。

## 执行清单（有序）

1. 基线快照：`grep -c "(To be filled by the team)" .trellis/spec/backend/*.md`（应为 5 文件 × 若干处）；`git status --porcelain` 记录当前 dirty 集
2. 依序填写（每份都对照 `research/backend-conventions.md`）：
   - `directory-structure.md`
   - `database-guidelines.md`
   - `error-handling.md`
   - `logging-guidelines.md`
   - `quality-guidelines.md`
3. 更新 `index.md`：status 列 → `Ready`；语言说明 → 中文；删除/改写 "docs in English" 行
4. 全量验证（见下）
5. 报告 diff 摘要（每文件新增行数 + 关键规则数）

## 验证命令

```bash
# 1. 无占位符残留
grep -rn "To be filled by the team" .trellis/spec/backend/ | wc -l   # → 0

# 2. 锚点抽查（随机 5 个 file:line 路径存在）
# 3. 改动范围
git status --porcelain   # 仅 .trellis/spec/** + .trellis/tasks/**
```

- 不跑 pytest / ruff（纯文档，无代码改动）
- 锚点抽查：`ls trans_novel/llm/retrying.py` 等 5 个路径存在

## 停止规则 / 回滚

- 某 section 证据不足 → 显式写"待补充"，不编造（grep 验证不得因此造假）
- 内容与 recon 冲突 → 以代码为准，回查文件
- 回滚：`git checkout -- .trellis/spec/`（文档任务，零风险）
- 失败信号：占位符残留 > 0、锚点路径不存在、改动越出 .trellis/spec/**