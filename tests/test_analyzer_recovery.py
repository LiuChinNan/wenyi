"""Analyzer EmptyContentError 對半重投契約（2026-08-29，事故驅動）。

背景：cheap tier temp 0.3/0.5 各燒 12/15、9/15 章（thinking 燒盡預算不吐答案，
events 特徵 len=0 reasoning>0 fr=stop），原實作靜默回退 {} 造成整章證據歸零。
現行契約：首拋 EmptyContentError → 對半窗口（8000→4000）重投一次；
二次仍敗回退 {}（llm_ask_fallback 遙測留痕）；其他異常不重投直接回退。
"""

from types import SimpleNamespace
from typing import Any

from trans_novel.agents.analyzer import Analyzer
from trans_novel.llm.errors import EmptyContentError


class _StubClient:
    """最小 client 桩：complete_json 可編程（依呼叫次數拋錯/回值），收遙測事件。"""

    def __init__(self, script: list[Any]) -> None:
        self.script = script  # 每次呼叫依序彈出：Exception 拋出、其他原樣回傳
        self.calls: list[list[dict[str, str]]] = []
        self.events: list[tuple[str, dict[str, Any]]] = []

    def _emit_event(self, event: str, **data: Any) -> None:
        self.events.append((event, data))

    def complete_json(self, messages: list[dict[str, str]], *args: Any, **kwargs: Any) -> Any:
        self.calls.append(messages)
        item = self.script.pop(0) if self.script else None
        if isinstance(item, Exception):
            raise item
        return item


def _analyzer(client: _StubClient) -> Analyzer:
    config = SimpleNamespace(source_lang="ja", target_lang="zh_TW")
    return Analyzer(client, config)


def _source() -> str:
    # 5000+ 字元 + 尾端標記：全窗（8000）含標記、半窗（4000）截掉標記
    return "テスト" + "あ" * 5000 + "ENDMARK"


def test_empty_content_retries_with_halved_window() -> None:
    """首拋 EmptyContentError → 對半窗口重投 → 成功則正規化輸出。"""
    ok = {
        "terms": [
            {"source": "テスト", "target": "測試", "reading": "", "type": "TERM", "type_secondary": "", "note": "x"}
        ],
        "characters": [],
    }
    client = _StubClient([EmptyContentError(stage="Analyzer", tier="cheap", reasoning_len=999, completion_tokens=1), ok])
    agent = _analyzer(client)
    scope = agent.analyze_chapter(_source(), book_brief="b")
    assert len(client.calls) == 2
    first_user = client.calls[0][1]["content"]
    second_user = client.calls[1][1]["content"]
    assert "ENDMARK" in first_user  # 首次全窗
    assert "ENDMARK" not in second_user  # 重投半窗截掉尾端
    assert any(e == "analyzer_empty_retry" for e, _ in client.events)
    assert scope["terms"][0]["source"] == "テスト"


def test_empty_content_second_failure_returns_empty() -> None:
    """二次仍燒盡 → default={} 回退，且 llm_ask_fallback 遙測留痕。"""
    client = _StubClient(
        [
            EmptyContentError(stage="Analyzer", tier="cheap", reasoning_len=1, completion_tokens=1),
            EmptyContentError(stage="Analyzer", tier="cheap", reasoning_len=2, completion_tokens=1),
        ]
    )
    agent = _analyzer(client)
    scope = agent.analyze_chapter(_source(), book_brief="b")
    assert scope["terms"] == [] and scope["characters"] == []
    assert len(client.calls) == 2
    assert any(e == "llm_ask_fallback" for e, _ in client.events)


def test_other_error_no_retry() -> None:
    """非 EmptyContentError 不重投：直接回退 {}，遙測留痕。"""
    client = _StubClient([ValueError("network boom")])
    agent = _analyzer(client)
    scope = agent.analyze_chapter(_source(), book_brief="b")
    assert scope == {}
    assert len(client.calls) == 1
    assert any(e == "llm_ask_fallback" for e, _ in client.events)
    assert not any(e == "analyzer_empty_retry" for e, _ in client.events)
