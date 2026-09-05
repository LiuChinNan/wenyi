"""LLM provider 的稳定抽象接口。"""

from __future__ import annotations

import logging
import threading
from abc import ABC, abstractmethod
from collections.abc import Callable
from datetime import datetime
from typing import Any

from .json_parser import parse_json_loose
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

    def usage_summary(self) -> dict[str, Any]:
        """返回累计 token 用量快照（totals + by_tier + cache_hit_rate）。"""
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
        """记录 I/O 后委派 provider 实现（log_llm_io 开时全量落盘）。"""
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
