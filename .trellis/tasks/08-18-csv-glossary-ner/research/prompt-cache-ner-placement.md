# 研究：Prompt 缓存 × NER 放置设计（2026-08-18）

> 主上三问：1) system vs user prompt 设计（固定 system 命中 provider 缓存？）2) NER 清单该进 system 还是 user？3) 是否按章切分 NER 放 user prompt 减 token？
> 来源：lib-1（librarian，5 provider 缓存 + vLLM 专项，均带官方文档 URL）+ exp-2（explorer，现行 prompt 架构图，file:line）。

## 1. Provider 缓存事实（2026 现状）

| Provider | 机制 | 自动？ | 最小 token | TTL | 命中价 |
|---|---|---|---|---|---|
| Anthropic | 显式 `cache_control` | **否**（须标记） | 1024 | 5min/1h | read 0.1× / write 1.25-2× |
| OpenAI | 自动前缀缓存 | 是 | 1024 | 30min | cached 0.5× |
| DeepSeek | 自动磁盘缓存 | 是 | 未公布 | 持久 | hit ≈ 0.26× |
| Gemini 2.5+ | 隐式自动 | 是 | 2048/4096 | 隐式无操作 | 0.1-0.25× |
| OpenRouter | 透传上游 | — | 各上游 | 各上游 | 各上游 |
| **vLLM V1** | RadixAttention 块哈希 | **默认开** | 完整块 16 token | LRU 淘汰 | 无账单（省 TTFT/吞吐） |

**通用原理**：所有 provider 缓存「稳定前缀」。命中 = 前缀逐 token 完全一致 + TTL 内 + 达最小 token。

**vLLM 要点（专项）**：
- V1 默认 `enable_prefix_caching=True`（V0 旧版需显式开）。
- system message 经 chat template 渲染为请求前缀头部 → 固定 system 跨请求自动命中。
- 块哈希链 = 前缀任一 token 变 → 整链断裂不命中。system 内容（含空白/模板/顺序）必须逐 token 不变。
- `cache_salt` 加盐隔离——单用户管线**不要设随机 salt**，否则跨章不共享。
- 命中观测：`vllm:prefix_cache_hits/queries`（Prometheus）+ LoggingStatLogger 每 5s。
- LRU 淘汰受 `gpu_memory_utilization`（默认 0.92）约束；长 system 前缀常驻显存，章节间隔过长会被淘汰。
- TTFT 收益：命中跳过 system 前缀 prefill；2000 token 固定 system ≈ 省数十~数百 ms/章（机制推导，非官方 benchmark）。

## 2. 现行 prompt 架构（exp-2 地图，关键点）

- system/user 严格两条消息（agents/base.py:26-86）。
- **glossary 全进 user `$glossary`**（translator/reviewer/polisher/extractor/title/review_fixer 六处），chapter-scope 已实现（`_chapter_term_snapshot` orchestrator.py:1941-1948，`terms_in` 过滤本章命中）。
- **NER T09 块进 user `$nlp_annotations`**（prompts.py:84, 428）+ system 条件追加 `NLP_ANNOTATION_RULE`（translator.py:44-45）。
- **F2 内联 `<X-NER>`**：源文自带标签，仅 system 追加 `INLINE_ANNOTATION_RULE`（translator/analyzer/synopsis）。
- 缓存约定已文档化：prompts.py:7-12（DeepSeek 前缀缓存，system 静态、user 静态→动态排列）。
- LLMClient 无显式 cache_control 参数（llm/base.py:51-62）；usage 已追踪 cache_hit_rate。

## 3. 综合结论（三问答案）

**Q1：固定 system 命中缓存？** 是——OpenAI/DeepSeek/Gemini/vLLM 自动命中稳定 system 前缀；**Anthropic 例外**：须显式 `cache_control`（当前 LLMClient 无此参数，走 Anthropic/OpenRouter-Anthropic 时 system 不缓存——潜在缺口）。

**Q2：NER 进 system 还是 user？** **user**。理由（对抗性）：
- NER 每章/每批可变 → 进 system 会破坏整条前缀 → 连固定指令部分一起失去缓存（Anthropic 每章还多付 write 1.25-2×）。
- 放 user：system 前缀稳定照常命中；NER 本身可变、放哪都不缓存，零损失。
- 现行架构已正确（glossary/NER 都在 user）；仅「规则文本」在 system，且是静态文本。

**Q3：按章切分 NER 放 user prompt？** 是——但正确框架是「NER 本就不该进 system」，问题不是「减 system 字数」而是「减每 call token + 聚焦」。csv 有 chapter 列 → 按章过滤该章实体（precedent = `_chapter_term_snapshot`）；同 surface 聚合 + occurrence_count。收益：token 少、噪声低、LLM 遵循好；user 内容不缓存，过滤不影响缓存。

## 4. 对抗性发现（待决）

1. **system 条件追加会分裂缓存前缀**：`NLP_ANNOTATION_RULE`/`INLINE_ANNOTATION_RULE` 按有无标注条件追加 → 同书内混合标注/未标注章时 system 前缀不一致 → 缓存分裂。修法：system 全静态（规则文本恒在，语义「无标注忽略」）或规则移 user。
2. **Anthropic cache_control 缺口**：若 Anthropic 为目标 provider，LLMClient 需加 `cache_system_prompt` 开关（按 provider 能力附加 cache_control）。
3. **vLLM cache_salt**：勿设随机 salt（现行代码未设，OK）。
4. **NER 章级过滤完整性**：csv 按 occurrence 逐章记录 → 实体出现于 ch2 必有 ch2 行（fix-nlp 全章跑过才成立）；若 csv 只覆盖部分章，章过滤会漏跨章名。需确认 csv 覆盖完整性。

## 5. 设计方向（geju/goudi）

- **geju**：NER 作为「按章 user-prompt 上下文」（csv 过滤 + 聚合），glossary 管线与 translator 同源消费；system 变纯静态（无条件追加）→ 前缀缓存保证。
- **goudi 最小步**：现行架构已大体正确；改动 = ①NER 注入保持 user（已是）②csv 按章过滤 + surface 聚合（本 task 核心）③system 条件追加改静态（可选，防分裂）④Anthropic cache_control（仅当用 Anthropic）。

## 来源
- Anthropic: platform.claude.com/docs/en/build-with-claude/prompt-caching
- OpenAI: developers.openai.com/api/docs/guides/prompt-caching
- DeepSeek: api-docs.deepseek.com/guides/kv_cache、/quick_start/pricing
- Gemini: ai.google.dev/gemini-api/docs/caching、/optimization、/pricing
- OpenRouter: openrouter.ai/docs/guides/best-practices/prompt-caching
- vLLM: docs.vllm.ai/en/stable/design/prefix_caching、/features/automatic_prefix_caching、/design/metrics、/serving/online_serving/openai_compatible_server、/usage/v1_guide、/benchmarking/cli
- 本地架构: trans_novel/agents/prompts.py、agents/base.py、llm/base.py、assemble/translator.py、pipeline/orchestrator.py（exp-2 地图 file:line）