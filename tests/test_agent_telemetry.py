"""Agent 靜默回退遙測契約：_ask_json/_ask_text 吞例外回退前必須發 llm_ask_fallback 事件。

背景（2026-08-28 首跑事故）：cheap tier temp 0.3 下 12/15 章 EmptyContentError
被 _ask_json 靜默吞掉回 {}，terms/characters 全空且零日誌，無從排查。
"""

from types import SimpleNamespace
from typing import Any

from trans_novel.agents.base import Agent
from trans_novel.llm.errors import EmptyContentError


class _StubClient:
    """最小 client 桩：LLM 呼叫可編程拋錯，_emit_event 收事件。"""

    def __init__(self, error: Exception) -> None:
        self.error = error
        self.events: list[tuple[str, dict[str, Any]]] = []

    def _emit_event(self, event: str, **data: Any) -> None:
        self.events.append((event, data))

    def complete_json(self, *args: Any, **kwargs: Any) -> Any:
        raise self.error

    def complete(self, *args: Any, **kwargs: Any) -> str:
        """具體 complete 包裝器（鏡像 LLMClient 模板方法）。"""
        return self._complete(*args, **kwargs)

    def _complete(self, *args: Any, **kwargs: Any) -> str:
        raise self.error


def _agent(client: _StubClient) -> Agent:
    config = SimpleNamespace(source_lang="ja", target_lang="zh_TW")
    return Agent(client, config)


def test_ask_json_fallback_emits_event() -> None:
    """EmptyContentError 回退 {} 前必須發 llm_ask_fallback，帶完整診斷欄位。"""
    client = _StubClient(
        EmptyContentError(
            stage="Analyzer", tier="cheap", reasoning_len=123, completion_tokens=456
        )
    )
    agent = _agent(client)
    result = agent._ask_json("s", "u", tier="cheap", default={})
    assert result == {}
    assert len(client.events) == 1
    event, data = client.events[0]
    assert event == "llm_ask_fallback"
    assert data["agent"] == "Agent"
    assert data["tier"] == "cheap"
    assert data["error_type"] == "EmptyContentError"
    assert data["reason"] == "empty_content"
    assert data["reasoning_len"] == 123
    assert data["completion_tokens"] == 456


def test_ask_text_fallback_emits_event() -> None:
    """_ask_text 同契約：回退 default 前發事件。"""
    client = _StubClient(ValueError("boom"))
    agent = _agent(client)
    assert agent._ask_text("s", "u", tier="fast", default="x") == "x"
    event, data = client.events[0]
    assert event == "llm_ask_fallback"
    assert data["error_type"] == "ValueError"
    assert "reason" not in data  # 一般例外無 reason 欄位，不硬塞


def test_ask_json_raise_path_no_event() -> None:
    """未給 default 時照常拋出（嚴格路徑），不發回退事件。"""
    client = _StubClient(ValueError("boom"))
    agent = _agent(client)
    raised = False
    try:
        agent._ask_json("s", "u", tier="cheap")
    except ValueError:
        raised = True
    assert raised
    assert client.events == []
