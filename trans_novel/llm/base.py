"""LLM provider 的稳定抽象接口。"""

from __future__ import annotations

import logging
import threading
from abc import ABC, abstractmethod
from collections.abc import Callable
from datetime import datetime
from typing import Any

from .json_parser import parse_json_loose
from .replay_cache import LLMReplayCache, build_replay_key
from .usage import UsageTracker

Messages = list[dict[str, str]]
EventSink = Callable[..., None]
_LOGGER = logging.getLogger(__name__)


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

    def usage_summary(self) -> dict[str, Any]:
        """返回累计 token 用量快照（totals + by_tier + cache_hit_rate）。

        顺带 flush replay 缓存（2026-10-22 vote-replay-memoize）：
        各 CLI 命令收尾时都会打印用量快照，是确定的收尾点；未达
        ``flush_every`` 批次阈值的少量新 key 在此落盘，进程退出不再丢。
        未绑定缓存 / 无新增 key 时为 no-op。
        """
        if self._replay_cache is not None:
            try:
                self._replay_cache.flush()
            except Exception:
                pass  # 收尾落盘失败不中断用量报告
        return self.usage.summary()

    def validate_credentials(self) -> None:
        """校验 provider 调用所需凭据；本地或测试 provider 默认免检。"""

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
        """
        cache = self._replay_cache
        key = build_replay_key(stage, tier, json_mode, max_tokens, messages) if cache is not None else None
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
        if cache is not None:
            cache.put(key, text)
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
