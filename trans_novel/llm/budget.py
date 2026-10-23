"""LLM 请求预算共享模块（Option A 总帐口径，2026-10-23 主上定案）。

ledger = ``cfg.llm.max_tokens`` = 单请求 input+output 总帐（本地 vLLM 单进程
可达 200k，两并发进程各分 100k）。约束：

- split 基准：``est_input <= ledger − 该调用输出下限``（``input_budget_for``）；
- 输出生效：``LLMClient.complete`` 内 ``clamp_output_tokens``
  （显式参数原样或 fail-loud；None 参数派生 ``ledger − est``，不足 floor 则
  fail-loud）；
- probe（``GET /models → max_model_len``）仅作服务端现实校验（warn-only），
  不参与 split 基准；
- ledger 未配置 → 全部恒等（D4 定稿：不猜 fallback；调用方走 LEGACY 路径）。

本模块零 LLM 依赖（纯函数 + 一次 httpx 探测），agents 与 pipeline 双向可依赖。
"""

from __future__ import annotations

import math
import os
from collections.abc import Callable
from typing import Any

# prompt 字符→token 换算比。两次实测：术语表 408,035 字符 ≈ 180,001 tokens
# （≈2.27 字符/token）；CJK 译文散文 92,092 字符 ≈ 63,709 tokens（≈1.45）。
# 2026-10-24 校准：1.5 在散文面低估 3.8%，改取 1.4 为保守下界
# （低于已观测最密 1.45，留约 3% 余量），estimate ≥ 真实值，
# 拆半偏多属安全方向（宁可多拆，不可漏拆）。
_PROMPT_CHARS_PER_TOKEN = 1.4

# clamp 输出下限：与 provider thinking 档 ``max(max_tokens, 4096)`` 对齐。
CLAMP_FLOOR = 4096

# 服务端窗口探测缓存（key=base_url，成功才写；失败不写，下次调用重试。
# 探测代价 = 一次 httpx 10s 超时，可接受）。translation/understanding/
# consistency 三调用方同享，进程内零重复探测；server 重启/换模型 →
# 新进程自然刷新。
_probe_cache: dict[str, int] = {}


def estimate_prompt_tokens(system: str, user: str) -> int:
    """估算一次 LLM 请求的 prompt token 数（保守下界，ceil 向上取整）。

    est = ceil((len(system) + len(user)) / _PROMPT_CHARS_PER_TOKEN)。
    """
    return math.ceil((len(system) + len(user)) / _PROMPT_CHARS_PER_TOKEN)


def estimate_messages_tokens(messages: list[dict[str, Any]]) -> int:
    """base.complete() 接线用：对全部消息 content 求和后保守换算。

    （审查 D1：complete 拿到的是 messages 列表，不是 system/user 二元组；
    漏掉 system 部分会低估。content 非 str 时按空串计。）
    """
    total = 0
    for message in messages:
        content = message.get("content", "") if isinstance(message, dict) else ""
        total += len(content) if isinstance(content, str) else 0
    return math.ceil(total / _PROMPT_CHARS_PER_TOKEN)


def split_batch_by_budget(
    batch: list,
    render_batch: Callable[[list], tuple[str, str]],
    budget_tokens: int,
    *,
    item_label: str = "批次",
) -> list[list]:
    """超输入预算时折半重算，递归至每批达标。

    ``render_batch`` 是渲染回调（拆半后随半批重算子集，只控批边界、
    不改 prompt 内容结构）。单条仍超预算 → ``ValueError``（配置/数据错误，
    不静默截断）。``item_label`` 只用于 fail-loud 文案
    （标题批沿用既有"单条标题批仍超预算"字样，测试字节断言依赖）。
    """
    system, user = render_batch(batch)
    est = estimate_prompt_tokens(system, user)
    if est <= budget_tokens:
        return [batch]
    if len(batch) == 1:
        chars = len(system) + len(user)
        raise ValueError(
            f"单条{item_label}仍超预算：chars={chars}，est_tokens={est}，"
            f"budget_tokens={budget_tokens}"
        )
    mid = len(batch) // 2
    left = split_batch_by_budget(batch[:mid], render_batch, budget_tokens, item_label=item_label)
    right = split_batch_by_budget(batch[mid:], render_batch, budget_tokens, item_label=item_label)
    return left + right


def input_budget_for(ledger: int, output_need: int) -> int:
    """split 基准：``ledger − 该调用输出下限``；<= 0 → fail-loud。"""
    budget = ledger - output_need
    if budget <= 0:
        raise ValueError(
            f"请求输入预算 <= 0：ledger={ledger}，output_need={output_need}"
        )
    return budget


def clamp_output_tokens(
    max_tokens: int | None,
    est_input: int,
    ledger: int,
    floor: int = CLAMP_FLOOR,
) -> int:
    """Option A 输出生效（两分支语义，审查 D2）：

    - 显式给定 → ``remaining >= param`` 原样返回；
      ``remaining < param`` → fail-loud（索取超总帐余量）。
      **floor 不适用于显式小参数**（synopsis 600 / dialog_attribution 2000
      原样生效）。
    - None → 返回 ``remaining``；``remaining < floor`` → fail-loud。
    """
    remaining = ledger - est_input
    if max_tokens is not None:
        if remaining < max_tokens:
            raise ValueError(
                f"请求总帐不足：ledger={ledger}，est_input={est_input}，"
                f"索取输出上限={max_tokens}"
            )
        return max_tokens
    if remaining < floor:
        raise ValueError(
            f"请求总帐不足：ledger={ledger}，est_input={est_input}，"
            f"输出下限={floor}"
        )
    return remaining


def probe_server_window(store: Any, client: Any) -> int | None:
    """服务端上下文窗口探测（拆分基准不再用它，只作现实校验）。

    对 ``client.base_url`` 发一次 ``GET /models``（Bearer 认证同既有 client），
    取 ``data[0].max_model_len``。客户端未暴露 base_url（离线 FakeClient）→
    返回 None。探测失败 → 记 ``prompt_budget_probe_failed`` 事件并抛明确错误
    （fail loud，不猜测；ledger 路径调用方自行 catch 后 warn-only 继续，
    LEGACY 路径保持既有 raise 语义）。成功记 ``prompt_budget_probe`` 事件。
    结果按 base_url 缓存（成功才写）。
    """
    base_url = getattr(client, "base_url", None)
    if not base_url:
        return None
    if base_url in _probe_cache:
        return _probe_cache[base_url]
    url = base_url.rstrip("/") + "/models"
    headers: dict[str, str] = {}
    api_key_env = getattr(client, "api_key_env", None)
    if api_key_env:
        api_key = os.environ.get(api_key_env, "").strip()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
    try:
        import httpx

        resp = httpx.get(url, headers=headers or None, timeout=httpx.Timeout(10.0))
        resp.raise_for_status()
        data = resp.json()
        items = data.get("data") or []
        if not items:
            raise ValueError("探测 /models 返回空 data 列表")
        raw = items[0].get("max_model_len")
        if raw is None:
            raise ValueError("探测 /models 缺 max_model_len 字段")
        max_model_len = int(raw)
        if max_model_len <= 0:
            raise ValueError(f"max_model_len 非正数：{max_model_len}")
    except Exception as exc:
        store.log_event(
            "prompt_budget_probe_failed",
            url=url,
            error=repr(exc),
        )
        raise ValueError(f"探测服务端上下文窗口失败 {url}: {exc!r}") from exc
    _probe_cache[base_url] = max_model_len
    store.log_event("prompt_budget_probe", max_model_len=max_model_len)
    return max_model_len
