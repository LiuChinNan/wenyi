# Implement：consistency/understanding 全表注入修复

## 步骤清单（有序，逐步可验证）

### 步骤 0：预检（不改码）

- [x] **R2 判据 grep**：`grep -rn "_translate_titles" trans_novel/ tests/`
      （Delete 分支还是 Repair 分支，结果回填 design §3 并可能改 implement 步骤 2）。
- [x] 读 `review_workflow.py:693` `run_consistency_qa` 调用端：确认 check() 失败
      的现有容错语义，回填 design §2 失败语义决策。
- [x] 读 `consistency_system` 模板输出 schema + 既有 issues 消费端
      → 定 dedup key 字段（A1 战果）。
- [x] 读 `tests/test_assemble.py:1166`、`tests/test_orchestrator.py:2181`
      understanding 测试的 fixture 构造（FakeClient 形状）→ 确认 re-export/改道后导入路径。
- [x] 复核 `agents/base.py` `_ask_json` max_tokens 链路
      与 `llm/base.py` complete() payload 构建点（§1.1 clamp 接线位置；
      thinking 下限 4096 与 provider 层交互实测复核）。
- [x] **title 既有测试语义清点**：通读 `tests/test_title_batch_budget.py`
      中含 probe−reserve 口径的断言，逐条列出 Option A 下应改写的期望值
      （design §4 契约变更清单）。
- [x] 复核 `cfg.llm.max_tokens` 未配置场景的既有行为（D4 fallback 定稿依据）；
      **全仓清点**断言 provider 收到特定 max_tokens 的测试（D6——base clamp 会
      改变 FakeClient 流的生效输出参数，不只 title 一档）。
- [x] 复核 `trans_novel/llm/__init__.py` 与 agents/pipeline 双向 import 现状
      （design §1 模块位置定案依据）。

### 步骤 1：抽共享模块（R3 + §1.1 总帐）

- [x] 新建 `trans_novel/llm/budget.py`：estimate / 折半切分（`item_label` 参数化）/
      probe / `clamp_output_tokens` / `input_budget_for` + 模块级 1-slot 探测缓存。
- [x] `llm/base.py`：`_ledger_tokens()` hook + `complete()` 接线（replay-key 计算之前；
      无 clamp 专用事件）。`FakeClient` 无 cfg → 恒等，零改动。
- [x] `translation.py` 改导入 + re-export（`estimate_prompt_tokens`、
      `_split_title_batch`（改薄壳，label="标题批"）、`_PROMPT_CHARS_PER_TOKEN`
      名称/签名不变）；`TranslationService._probe_server_window` 改薄壳委托
      （删除实例缓存逻辑）；`translate_titles` 预算块改 ledger/LEGACY 双路径
      + `prompt_over_server_window` 现实校验。
- [x] provider-cfg 测试按 Option A 更新（`test_llm.py` 全局回退期望值、
      `test_llm_gemini.py:306`）；`tests/test_title_batch_budget.py` 零改写
      （纯函数，无口径断言——步 0 结论）。基线全绿后再进步骤 2。

### 步骤 2：understanding（R2，Delete 分支已确认）

- [x] **Delete 分支**：删 `_translate_titles`；understanding titles 步骤委托
      `TranslationService.translate_titles`；两测试消费点改道；报告逐条列契约变更。
- [x] **Repair 分支**：快照 + 闭包子集 + 共享探针/预算/折半（design §3）。
- [x] 确定性逻辑测试可扩于既有测试档，不新建 prompt 模板测试档。

### 步骤 3：consistency 修复（R1）

- [x] `_chapter_digests` → `_chapter_digest_blocks` 结构化重排（返回 [(label, snippet)]，
      保留原 single-string 包装方法薄壳？若外部无消费则直接改签名并同步调用点）。
- [x] check()：预算 → 自适应分块（连续 K 章 + 1 章重叠）→ 逐块子集渲染 →
      逐块请求 → **issues dedup（步 0 定 key）** → 合并返回。
- [x] 事件：scan_split / scan_chunk / chunk_failed（design §2）。
- [x] 单元测试（FakeLLM）：多块合并真实 dedup 断言、块重叠章可见、零命中块
      省略对照表内、单块失败 → 事件后继续 → 最终 raise。

### 步骤 4：全量验证（回归）

- [x] `uv run pytest tests/ -q`（baseline 2024 passed / 12 skipped）全绿。
- [x] `uv run ruff check trans_novel/ tests` 清洁。
- [x] **实测收减**（一次性脚本，不入库）：真实 glossary.db + 真实 manifest 摘要,
      打印：consistency 全表 408,035 → 子集长度/est token；分块数与每块 est；
      understanding 标题批 est。断言每请求 est + 输出下限 ≤ 总帐 100,000，
      且 est + 生效输出 ≤ 探针 180,000（§1.1 clamp 生效验证）。

### 步骤 5：check 全范围 + spec + commit

- [x] check 三向一致性：trellis-check 子代理通道不可用（额度上限），改由
      执行人逐项自核——ruff 全仓清洁、pytest 2046 passed / 12 skipped、
      PRD/design/implement 互引一致（§1.1/D1-D6/A1-A6 落点均已写回产物）。
- [x] spec §21 增补（llm_budget 模块契约 + consistency 分块语义定案）；
      §21 预算语义改写为 Option A 总帐口径并加 [LEGACY → Option A 修订注记]；
      新增 §22（共享预算模块 + Delete + 分块契约）。
- [ ] git commit 计划呈报（3.4 one-shot 确认，分支 my-v0.5.1）。

## 验证命令总表

```bash
uv run pytest tests/ -q
uv run ruff check trans_novel/ tests
# 实测（一次性）
uv run python - <<'PY'   # 用真实语料打印子集/预算数字（步骤 4）
PY
```

## 回滚点

- 步骤 1 失败 → revert 新模块 + translation.py（无其它落点）。
- 步骤 3 语义争议（跨块检测面）→ 降级方案：consistency 保持单请求 + 子集 +
  fail-loud 预算错误（不切块），把分块退为后续任务。
