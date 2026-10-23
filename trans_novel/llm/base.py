"""LLM provider 的稳定抽象接口。"""

from __future__ import annotations

import logging
import threading
from abc import ABC, abstractmethod
from collections.abc import Callable
from datetime import datetime
from typing import Any

from .budget import clamp_output_tokens, estimate_messages_tokens
from .json_parser import parse_json_loose
from .replay_cache import LLMReplayCache, build_replay_key
from .usage import UsageTracker

Messages = list[dict[str, str]]
EventSink = Callable[..., None]
_LOGGER = logging.getLogger(__name__)

# in-flight 等待超时 = provider HTTP 超时 + 30s slack（2026-10-22 llm-redundancy-fix M1a）：
# 14:04 空回应 ~7 分钟，wait 必须长过 provider 超时，否则 waiter 会在第一笔
# 尚未完成时提前重打。未设 provider_timeout 时回退 600s（config.py:150 默认值）。
_INFLIGHT_WAIT_SLACK = 30
_DEFAULT_PROVIDER_TIMEOUT = 600


class LLMClient(ABC):
    """所有 provider 实现此接口。"""

    def __init__(self) -> None:
        """为 provider 初始化独立的用量统计器和可选事件出口。"""
        self.usage = UsageTracker()
        self._event_sink: EventSink | None = None
        self._event_sink_lock = threading.Lock()
        self._io_sink: Callable[..., None] | None = None
        self._io_sink_lock = threading.Lock()
        self._io_pair_lock = threading.Lock()
        # LLM 请求位元组级 memoize 缓存（2026-10-22 vote-replay-memoize）；
        # 未绑定（None）时 complete 行为与历史行为逐位元等价。
        self._replay_cache: "LLMReplayCache | None" = None
        # M1a（2026-10-22 llm-redundancy-fix）：in-flight coalescing 表
        # （key -> 完成信号）：同 key 并发调用合并——第一笔 in-flight 期间，
        # 后到者等待其完成并回放成功响应（only-success 契约不变：失败不 put）。
        self._inflight: dict[str, threading.Event] = {}
        self._inflight_lock = threading.Lock()
        # provider HTTP 超时（秒）：有配置超时的 provider 在 __init__ 写入本字段
        # （OpenAI-compatible 家族 / Gemini）；未设定时回退 600s 默认
        # （config.py:150 LLMConfig.timeout 默认值）。
        self.provider_timeout: float | None = None
        # in-flight 等待超时覆写（测试用；None = provider_timeout + 30s slack）。
        self._inflight_wait_override: float | None = None

    def set_event_sink(self, sink: EventSink | None) -> None:
        """绑定运行事件出口；Orchestrator 用它把重试实时写入书籍日志。"""
        with self._event_sink_lock:
            self._event_sink = sink

    def _emit_event(self, event: str, **data: Any) -> None:
        """线程安全地发送 provider 事件，日志失败不得掩盖原始模型异常。"""
        with self._event_sink_lock:
            sink = self._event_sink
            if sink is None:
                return
            try:
                sink(event, **data)
            except Exception:  # noqa: BLE001 - 可观察性故障不能改变模型调用语义
                _LOGGER.exception("Failed to write LLM event: %s", event)

    def set_io_sink(self, sink: Callable[..., None] | None) -> None:
        """绑定全量 LLM I/O 审计日志出口（llm_request_logs.jsonl 单文件双行成对）。"""
        with self._io_sink_lock:
            self._io_sink = sink

    def set_replay_cache(self, cache: LLMReplayCache | None) -> None:
        """绑定 LLM 请求位元组级 replay 缓存（2026-10-22 vote-replay-memoize）。"""
        self._replay_cache = cache

    def _inflight_wait_timeout(self) -> float:
        """in-flight 等待超时：provider 超时 + 30s slack（M1a）。

        provider 未上报超时（`provider_timeout is None`，如本地/fake provider）
        时回退 600s 默认值。测试可经 `_inflight_wait_override` 覆写为小值。
        """
        if self._inflight_wait_override is not None:
            return self._inflight_wait_override
        base = self.provider_timeout if self.provider_timeout else _DEFAULT_PROVIDER_TIMEOUT
        return base + _INFLIGHT_WAIT_SLACK

    def usage_summary(self) -> dict[str, Any]:
        """返回累计 token 用量快照（totals + by_tier + cache_hit_rate）。

        顺带 flush replay 缓存（2026-10-22 vote-replay-memoize）：
        各 CLI 命令收尾时都会打印用量快照，是确定的收尾点；未达
        ``flush_every`` 批次阈值的少量新 key 在此落盘，进程退出不再丢。
        未绑定缓存 / 无新增 key 时为 no-op。

        R2（2026-10-22 llm-redundancy-fix）计量注记：``cache_hit_rate=0.0``
        是本地计量缺口，不是真实命中率——vLLM 的
        ``/v1/chat/completions`` 返回 ``prompt_tokens_details: null`` 时无
        cached_tokens 可计；真实托付值以 server `/metrics`
        （``vllm:prefix_cache_queries_total``/``hits_total``）对拍核算。
        若 provider 升级回填 ``prompt_tokens_details``，本地计量自动生效。
        """
        if self._replay_cache is not None:
            try:
                self._replay_cache.flush()
            except Exception:
                pass  # 收尾落盘失败不中断用量报告
        return self.usage.summary()

    def validate_credentials(self) -> None:
        """校验 provider 调用所需凭据；本地或测试 provider 默认免检。"""

    def _ledger_tokens(self) -> int | None:
        """Option A 总帐 hook：有 ``cfg.max_tokens`` 的 provider 返回总帐，否则 None。

        全部真实 provider 经 ``OpenAICompatibleBaseClient``/``GeminiClient`` 持有
        ``self.cfg``；``FakeClient`` 无 cfg → None → clamp 恒等（fake 路径零 churn）。
        未配置（None/非正）→ None（D4 定稿：不猜 fallback）。
        """
        cfg = getattr(self, "cfg", None)
        value = getattr(cfg, "max_tokens", None)
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            return None
        return value

    @abstractmethod
    def _complete(
        self,
        messages: Messages,
        *,
        tier: str = "strong",
        json_mode: bool = False,
        max_tokens: int | None = None,
        stage: str | None = None,
        schema: dict[str, Any] | None = None,
    ) -> str:
        """返回模型回复的纯文本；stage 仅用于用量归因。

        schema 给出时隐式开启 json_mode（合法 JSON 结构约束），具体 provider
        决定是否以文法级 json_schema 强制，或降级为 json_object + prompt 提示。
        """
        raise NotImplementedError

    def complete(
        self,
        messages: Messages,
        *,
        tier: str = "strong",
        json_mode: bool = False,
        max_tokens: int | None = None,
        stage: str | None = None,
        schema: dict[str, Any] | None = None,
    ) -> str:
        """记录 I/O 后委派 provider 实现（log_llm_io 开时全量落盘）。

        B 案（2026-10-22 vote-replay-memoize）：位元组级 memoize——同一 payload
        （stage|tier|json_mode|max_tokens|messages 完整序列）命中缓存时直接回放
        缓存回应（零网络），日志仍写一条 memoize 标记成对（log 只增不断，
        统计仍可算重复率）；未命中且成功才写入缓存（失败请求不推进缓存）。

        M1a（2026-10-22 llm-redundancy-fix）：in-flight coalescing——同 key 的
        并发调用合并：第一笔 in-flight 期间，后到者等待其完成并回放成功响应
        （事件 `llm_inflight_coalesced` + memoized 成对日志）；等待者超时或第一笔
        失败（无 put）→ 后到者自行重入 provider（不递归；第一笔 finally 会 pop
        key，循环必然终止）。错误回应不被 in-flight 或快取回放（only-success）。
        未绑定 replay cache（`cache is None`）时走历史行为（无 in-flight 表，
        逐位元等价）。

        Option A（2026-10-23）：ledger 已配置时先 clamp 输出上限
        （`ledger − est_input` 口径），位于 replay-key 计算之前，使
        key/日志/审计一致记录生效值；clamp 不足即 fail-loud（调用方分批）。
        """
        ledger = self._ledger_tokens()
        if ledger is not None:
            max_tokens = clamp_output_tokens(
                max_tokens, estimate_messages_tokens(messages), ledger
            )
        cache = self._replay_cache
        key = build_replay_key(stage, tier, json_mode, max_tokens, messages) if cache is not None else None
        # 逾時逸出標記：waiter 逾時後不再重等，直接重入 provider（不連坐，
        # provider 計數 +1；第一筆的 finally 會 pop key，迴圈保證終止）。
        escaped_timeout = False
        while True:
            if cache is not None:
                cached = cache.get(key)
                if cached is not None:
                    request_ts = datetime.now().astimezone().isoformat(timespec="seconds")
                    request_record = {
                        "ts": request_ts,
                        "tier": tier,
                        "stage": stage,
                        "json_mode": json_mode,
                        "max_tokens": max_tokens,
                        "messages": messages,
                        "memoized": True,
                    }
                    response_record = {
                        "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
                        "tier": tier,
                        "stage": stage,
                        "content": cached,
                        "memoized": True,
                    }
                    self._emit_event("llm_replay_hit", stage=stage, tier=tier)
                    self._emit_pair(request_record, response_record)
                    return cached

            if cache is None:
                break  # 未绑定缓存：保持历史行为（无 in-flight 表）

            with self._inflight_lock:
                inflight_ev = self._inflight.get(key)
            if inflight_ev is not None and not escaped_timeout:
                # 同 key 有 in-flight 调用 → 等待其完成，不第二打 provider。
                completed = inflight_ev.wait(timeout=self._inflight_wait_timeout())
                if completed:
                    cached = cache.get(key)
                    if cached is not None:
                        request_ts = datetime.now().astimezone().isoformat(timespec="seconds")
                        request_record = {
                            "ts": request_ts,
                            "tier": tier,
                            "stage": stage,
                            "json_mode": json_mode,
                            "max_tokens": max_tokens,
                            "messages": messages,
                            "memoized": True,
                        }
                        response_record = {
                            "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
                            "tier": tier,
                            "stage": stage,
                            "content": cached,
                            "memoized": True,
                        }
                        self._emit_event("llm_inflight_coalesced", stage=stage, tier=tier)
                        self._emit_pair(request_record, response_record)
                        return cached
                # 完成但無 put（第一筆失敗）或逾時 → 重入自行重打 provider（不連坐）。
                escaped_timeout = True
                continue

            # 無同 key in-flight（或逾時後重入）→ 登記為先手。
            ev = threading.Event()
            with self._inflight_lock:
                self._inflight[key] = ev
            request_ts = datetime.now().astimezone().isoformat(timespec="seconds")
            request_record = {
                "ts": request_ts,
                "tier": tier,
                "stage": stage,
                "json_mode": json_mode,
                "max_tokens": max_tokens,
                "messages": messages,
            }
            try:
                text = self._complete(
                    messages,
                    tier=tier,
                    json_mode=json_mode,
                    max_tokens=max_tokens,
                    stage=stage,
                    schema=schema,
                )
                # put 必须发生在 ev.set() 之前：waiter 被唤醒后 cache.get 必中。
                if cache is not None:
                    cache.put(key, text)
                response_ts = datetime.now().astimezone().isoformat(timespec="seconds")
                response_record = {
                    "ts": response_ts,
                    "tier": tier,
                    "stage": stage,
                    "content": text,
                }
                self._emit_pair(request_record, response_record)
                return text
            except Exception as exc:
                error_ts = datetime.now().astimezone().isoformat(timespec="seconds")
                error_record = {
                    "ts": error_ts,
                    "tier": tier,
                    "stage": stage,
                    "content": "",
                    "error": str(exc),
                }
                self._emit_pair(request_record, error_record)
                # 失败路径不 put（only-success 契约）；waiter 被 set 唤醒后 cache.get
                # 为 None → 重入自行重打，不回放错误响应。
                raise
            finally:
                # identity guard：只 pop 自己登記的 event——逾時逸出者可能已
                # 重登記新 event，先手不得誤刪（否則第三路會重新註冊再打一次）。
                with self._inflight_lock:
                    current = self._inflight.get(key)
                    if current is ev:
                        self._inflight.pop(key, None)
                ev.set()

        # 未绑定缓存的历史路径（byte-identical）：直接打 provider。
        request_ts = datetime.now().astimezone().isoformat(timespec="seconds")
        request_record = {
            "ts": request_ts,
            "tier": tier,
            "stage": stage,
            "json_mode": json_mode,
            "max_tokens": max_tokens,
            "messages": messages,
        }
        try:
            text = self._complete(
                messages,
                tier=tier,
                json_mode=json_mode,
                max_tokens=max_tokens,
                stage=stage,
                schema=schema,
            )
        except Exception as exc:
            error_ts = datetime.now().astimezone().isoformat(timespec="seconds")
            error_record = {
                "ts": error_ts,
                "tier": tier,
                "stage": stage,
                "content": "",
                "error": str(exc),
            }
            self._emit_pair(request_record, error_record)
            raise
        response_ts = datetime.now().astimezone().isoformat(timespec="seconds")
        response_record = {
            "ts": response_ts,
            "tier": tier,
            "stage": stage,
            "content": text,
        }
        self._emit_pair(request_record, response_record)
        return text

    def _emit_pair(self, request_record: dict, response_record: dict) -> None:
        """线程安全地成对写入 I/O 审计日志；sink 未绑定时直接丢弃，sink 抛错吞掉。"""
        with self._io_pair_lock:
            sink = self._io_sink
            if sink is None:
                return
            try:
                sink("request", request_record)
                sink("response", response_record)
            except Exception:  # noqa: BLE001 - 可观察性故障不能改变模型调用语义
                _LOGGER.exception("Failed to write LLM I/O log pair")

    def complete_json(
        self,
        messages: Messages,
        *,
        tier: str = "strong",
        max_tokens: int | None = None,
        stage: str | None = None,
        schema: dict[str, Any] | None = None,
    ) -> Any:
        """要求 JSON 输出并解析。schema 透传给 complete。"""
        text = self.complete(
            messages,
            tier=tier,
            json_mode=True,
            max_tokens=max_tokens,
            stage=stage,
            schema=schema,
        )
        return parse_json_loose(text)
