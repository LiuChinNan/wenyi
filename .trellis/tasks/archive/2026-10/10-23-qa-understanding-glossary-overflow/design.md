# Design：consistency/understanding 全表注入 400 族修复

> 继承 `10-23-title-batch-glossary-overflow`（git e002164）的定型模式；
> 本档定三件事：共享模块边界、consistency 分块语义、understanding 移植口径。

## 1. 模块边界与签名（R3 共享 helper）

新文件 `trans_novel/llm/budget.py`（**llm 包**：agents 与 pipeline 双向可依赖——
pipeline→agents 为既有方向（runtime 导入 Synopsizer），agents→llm 亦为既有
（base/extractor 早已如此），agents→pipeline 反向新增才是违反定向；放
pipeline/ 目录会使 agents.consistency 逆流 ImportError 方向。校验：两个包的
既有 import 方向 grep 复核后再落档）：

```python
_PROMPT_CHARS_PER_TOKEN = 1.5          # 实测 ≈2.27；取小保 estimate ≥ 真实

def estimate_prompt_tokens(system: str, user: str) -> int
    # ceil((len(system)+len(user)) / 1.5)，纯函数
    # （base 层使用的本体是 estimate_messages_tokens，见下）

def estimate_messages_tokens(messages: list[dict]) -> int
    # 审查 D1：sum(len(m["content"])) / 1.5 ceil（含 system/user 全消息），
    # base.complete() 接线用；estimate_prompt_tokens 为其 (system,user) 薄壳

def split_batch_by_budget(
    batch: list, render_batch: Callable[[list], tuple[str, str]], budget_tokens: int
) -> list[list]
    # 折半递归（现 _split_title_batch 原体改名；单条超限 ValueError fail-loud）

def probe_server_window(store, client) -> int | None
    # GET client.base_url.rstrip('/')+'/models' → data[0].max_model_len
    # Bearer 认证同建 client（api_key_env）；失败 → prompt_budget_probe_failed + ValueError
    # 成功 → prompt_budget_probe 事件
```

- **探测缓存**：模块级 1-slot（key=base_url；成功才写、失败不写，探测重试
  代价 = 一次 httpx 10s 超时，可接受）。translation/understanding/consistency
  三调用方同享，进程内零重复探测；server 重启/换模型 → 新进程自然刷新。
  **title 任务的 TranslationService 实例缓存删除**，防止三路各自缓存。
- `translation.py`：`estimate_prompt_tokens`/`_split_title_batch`/`_PROMPT_CHARS_PER_TOKEN`
  改从新模块导入并 re-export（测试 `tests/test_title_batch_budget.py` 导入路径不变）；
  `TranslationService._probe_server_window` 保留薄壳（委托新函数）。
- dataclass-free：暂以简单签名为准（YAGNI）。
- **§1.1 请求总帐 ledger（2026-10-23 主上定案 Option A）**——新函数并入
  `llm/budget.py`，`LLMClient.complete` 一次接线覆盖全部调用：

  ```python
  def clamp_output_tokens(
      max_tokens: int | None, est_input: int, ledger: int, floor: int = 4_096
  ) -> int
      # 两分支语义（审查 D2）：
      #   max_tokens 显式给定 → remaining >= param 则原样返回；
      #     remaining < param → raise fail-loud（索取超总帐余量）；
      #     **floor 不适用于显式小参数**（synopsis 600 / dialog_attribution 2000 原样生效）
      #   max_tokens None → 返回 remaining；remaining < floor → raise fail-loud
      # remaining = ledger − est_input；floor 与 provider thinking 下限对齐（步 0 已核实：
      # provider 层 thinking 档 max(max_tokens,4096)，clamp floor 同值对齐）。
      # （审查闭环：显式路径永不"压低"（只 raise/原样）→ 无 clamp 专用事件；
      #   None 路径派生是常态（逐次落 = 风暴，审查 D3）；I/O 审计 request_record
      #   已记录生效 max_tokens，可观测性足够。）

  def input_budget_for(ledger: int, output_need: int) -> int
      # split 基准：ledger − output_need；<= 0 → raise ValueError fail-loud
  ```

  - clamp 在 `complete()` 构建 payload 前调用（`estimate_messages_tokens(messages)`
    → `clamp_output_tokens` → 传给 provider），**位于 replay-key 计算之前**，
    使 key/日志/审计一致记录生效值。**无 clamp 专用事件**（见上）。
  - ledger 来源：`LLMClient._ledger_tokens()` hook——默认实现读
    `self.cfg.max_tokens`（各 provider 均持有 `self.cfg`，步 0 已核实
    `openai_compatible.py:179`；`FakeClient` 无 cfg → 返回 None → **clamp 恒等**，
    fake 路径测试零 churn，D6 影响面收敛到 provider-cfg 测试）。
    未配置（None/非正）→ clamp 恒等（D4 定稿：不猜 fallback；translate_titles
    走 LEGACY probe−reserve 路径，行为逐字节不变）。
  - probe 降级为**服务端现实校验**：ledger 路径下 `ledger > max_model_len` →
    告警事件 `prompt_over_server_window`（warn-only，不 raise）；probe 自身失败 →
    `prompt_budget_probe_failed` 后**继续**（warn-only；真正的 fail-loud 留给
    后续真实请求）。LEGACY 路径（ledger None）探针语义不变（失败 raise）。
  - `cfg.llm.max_tokens` 从此是**总帐**：不再直接作为 provider 默认输出参数——
    无显式 max_tokens 的调用，输出参数 = clamp 由 ledger − est_input 推导的生效值；
    显式传参（如 dialog_attribution 2000）仍生效（clamp 取 min，同表契约）。
- **ledger 来源**：`cfg.llm.max_tokens`；未配置场景步 0 复核既有行为后定稿
  （候选 fallback = probe − 4_096，[INFERRED]；审查 D4）。
  **split 基准只依赖 ledger，与 probe 解耦**（审查 D5）——probe 仅为服务端
  现实校验；「ledger 未配置」走 LEGACY（probe−reserve，reserve=0）路径，
  「ledger 未配置且 probe None」回退粗分（LEGACY 契约，D4 定稿）。

## 2. consistency 分块语义（R1，S1 定案）

### 现状痛点
`check()` 单请求：全表（408k）+ 全部章摘要（22k）→ est 272k ≫ 总帐 100k。

### 修复数据流

```
manifest 全章 → _chapter_digest_blocks(store)          # [(label, snippet)]，600 字上限/章不变
     ↓
budget = input_budget_for(ledger, consistency 输出下限)    # ledger=100k；输出下限=QA issues JSON 估计
     ↓
初始块：连续 K 章一块，块间重叠 1 章                    # K 自适应：先按块字数粗估
     ↓
对每块：subset = terms_in(snapshot, 块拼接文本)
        est = estimate(system, user) → 超预算 → _split_块（半分，重叠随切保边界）
     ↓
逐块 complete_json（cheap）→ issues 合并（带 chapter 范围标注）
```

### 语义论证（诚实边界）

- 漂移检测核心 = 「摘要译文摘要」 vs 「表内 target 单一 SSOT」→ 每块自带
  命中子集即表锚点，**分块对术语译法漂移无损**（[强实证] extractor 的
  target 校准契约即此语义：`extractor.py:211`）。
- 跨章代词性别/文风漂移：模型自比对能力受块划分限制 → 重叠 1 章保证
  跨块边界章对同框可见；跨远距章的自比对为既有能力边界（单请求原本也
  依赖模型注意力，非契约保证）——标注 [INFERRED] 可接受，不入验收硬闸。

### 目标事件

- `consistency_scan_split`（before/after 块数；仅 N>1 落）
- 逐块完成事件 `consistency_scan_chunk`（chunk_index / chapters / est_tokens）
- 失败语义：单块失败 → `consistency_scan_chunk_failed` 事件后继续其余块；
  **任一块失败 → 最终 raise**（不静默降级总扫描结论；步 0 已核实消费端
  `review_workflow.py:693` 把 check() 异常转为 `consistency_qa_error` 事件 +
  返回 []——raise 在 agent 层可测 fail-loud，管线层保持既有韧性，分层语义成立）。
- dedup key 定稿（步 0 已核实 schema，
  `prompts.py:1249`）：issue 无 id 字段 → key = **(where, type, detail) 精确三元组**，
  保序、首个胜出；措辞不同的近似重复不合并（诚实残留，不入验收）。

### 重复 issues 去重（审查战果 A1；步 0 定稿）

分块重叠章在相邻块可能重复检出同一问题 → 合并期 **dedup**：key =
**(where, type, detail) 精确三元组**（schema 无 id 字段，`prompts.py:1249` 已核实），
保序、首个胜出；措辞不同的近似重复不合并（诚实残留）。dedup 后 issues
大小不增于未去重合集。

## 3. understanding 标题路径（R2——Prove-first 两分支）

### 步 0 判据（已证：Delete 分支）

- `grep -rn "_translate_titles" trans_novel tests` 全仓（步 0 已执行）：
  - 定义仅 `understanding.py:831` 一处；生产调用 **零**（`UnderstandingService`
    生产入口只有 `.build`（`preparation.py:59`）与 `._is_meta_chapter`；
    `orchestrator.py:60` 标题路径走 `TranslationService`）；
  - 消费仅两测试点（`tests/test_assemble.py:1166`、`tests/test_orchestrator.py:2181`）。
  → 走 **Delete 分支**（与已修 `TranslationService.translate_titles` 语义双胞胎；
  相邻章 digest（N-1/N/N+1 全 3 章窗）与 style 拼接是唯一分异——死代码能力，
  不随迁；`test_orchestrator.py:2156` 相邻章 digest 断言随函数同删，
  属契约变更，实现报告逐条列）。

### Delete 分支（执行路径）

1. `UnderstandingService._translate_titles` 整函数删除；
   理解阶段的 titles 步骤复用 `TranslationService.translate_titles`
   （understanding 已持有 runtime/glossary/store，接线面小）。
2. 两个测试消费点改道真服务；若测试原为校验「相邻章 digest 窗口」行为，
   该能力属于已归档 understanding 设计——capability 是否随迁 = 步 0 后判定，
   不可轻弃则录入 follow-up（不改本任务验收范围）。
3. Prompt 模板与 `$characters_rich` setdefault 不动（translation 路径已覆盖）。

### Repair 分支（若生产流量存在）

- 循环外 `terms = glossary.all_terms()` 快照；闭包 `terms_in(terms, titles)`
- 探针：probe 仅现实校验；预算 = `input_budget_for(ledger)`（cfg 未配置且
  probe None → 粗分回退，LEGACY）；否则 `split_batch_by_budget(coarse, closure, budget)`；
  digest 对位现状不动。
- **不移植 R4 角色 rich**：维护入口修复仅覆盖溢出（setdefault "" 保 schema 相容）。

## 4. 兼容与回滚

- **测试语义变更面（D6 步 0 清点结论）**：`tests/test_title_batch_budget.py`
  测纯函数（estimate/折半/char/digest），无 probe−reserve 口径断言 → **零改写**；
  真正受 Option A 影响的是 provider-cfg 测试：`tests/test_llm.py` 全局回退断言
  （`test_max_tokens_falls_back_to_global_default` 期望 100000 → 改为
  ledger − est）、`tests/test_llm_gemini.py:306` 同理；FakeClient 路径（无 cfg →
  clamp 恒等）零 churn。spec §21 加 [LEGACY → Option A] 修订注记（存决策轨迹）。
- 模板零改动（`consistency_system`/`title_translator_user` 均已存在）；
  `$characters_rich` 已是 setdefault，旧调用方无需传。
- re-export 保底：`translation.py` 的三个 helper 名称/签名不变 → 既有
  `tests/test_title_batch_budget.py` 与其它消费点零改动。
- 回滚点：整任务回滚 = revert 三个落点（`llm/budget.py` 新档 / consistency.py /
  understanding.py）+ translation.py re-export；无数据库/manifest 结构变化。

## 5. 风险

- 命中子集在整书摘要（22k 字符）上的命中率未实测——若子集仍超预算，
  R1 的块切分兜底（预算启发性收缩块长），验收 2 已把它作为实测断言。
- `_ask_json`/`complete` 全链在 ledger 口径下运行（§1.1）：consistency 未显式传
  max_tokens → 输出参数 = clamp 推导生效值（floor 4096），est 已受 input_budget
  守门 [KNOWN 主上定案]；实现时用实测 request payload 复核（implement 步骤含验证）。
