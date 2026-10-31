"""Analyzer.analyze 顶层键白名单测试（spec prompts-conventions.md §8 已知债收口）。

背景：merge V0.5 后 LLM 照畸形 JSON 示例输出退化 JSON，json_repair 宽松修复
产生垃圾键（"," / ""）原样落盘 analysis.json。本测试验证 analyze() 顶层白名单
过滤丢弃垃圾键，只保留 11 个合法键（2026-09-01 補 content_rating：prompt schema
要求輸出、rich_bible_brief 消費，舊 10 鍵白名單誤濾）。
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from trans_novel.agents.analyzer import Analyzer


class _StubClient:
    """最小 client 桩：complete_json 依序回传脚本值。"""

    def __init__(self, script: list[Any]) -> None:
        self.script = script
        self.calls: list[list[dict[str, str]]] = []

    def complete_json(self, messages: list[dict[str, str]], *args: Any, **kwargs: Any) -> Any:
        self.calls.append(messages)
        return self.script.pop(0) if self.script else {}

    def _emit_event(self, event: str, **data: Any) -> None:
        pass


def _analyzer(client: _StubClient) -> Analyzer:
    config = SimpleNamespace(source_lang="ja", target_lang="zh_TW")
    return Analyzer(client, config)


def _sample() -> str:
    return "テスト" + "あ" * 10


def test_analyze_drops_garbage_top_level_keys() -> None:
    """LLM 回传含垃圾键 "," / "" → analyze 结果只保留 10 个合法键。"""
    garbage = {
        ",": "R-18+",
        "genre": "x",
        "": "R-18+",
        "tone": "冷硬",
        "style_guide": "sg",
        "narration": "n",
        "pacing": "p",
        "register": "r",
        "dialogue_style": "d",
        "rhetoric": "rh",
        "characters": [{"source": "テスト", "target": "測試"}],
        "terms": [{"source": "単語", "target": "詞"}],
    }
    client = _StubClient([garbage])
    agent = _analyzer(client)
    result = agent.analyze(_sample())
    # 垃圾键被丢弃
    assert "," not in result
    assert "" not in result
    # 合法键保留（輸入未含 content_rating → 結果不含；白名單 11 鍵見
    # test_analyze_empty_llm_result）
    assert result["genre"] == "x"
    assert result["tone"] == "冷硬"
    assert result["style_guide"] == "sg"
    assert set(result.keys()) == {
        "content_rating",
        "genre",
        "world_setting",
        "r18_acts",
        "r18_scenes",
        "r18_dirty_talk",
        "tone",
        "style_guide",
        "narration",
        "pacing",
        "register",
        "dialogue_style",
        "rhetoric",
        "characters",
        "terms",
    }
    assert result["characters"] == [{"source": "テスト", "target": "測試"}]
    assert result["terms"] == [{"source": "単語", "target": "詞"}]


def test_analyze_empty_llm_result() -> None:
    """LLM 回传空/非 dict → 仍产出全部 11 个合法键（风格键空串 + 空列表）。"""
    client = _StubClient([{}])
    agent = _analyzer(client)
    result = agent.analyze(_sample())
    assert result == {
        "content_rating": "",
        "genre": "",
        "world_setting": "",
        "r18_acts": "",
        "r18_scenes": "",
        "r18_dirty_talk": "",
        "tone": "",
        "style_guide": "",
        "narration": "",
        "pacing": "",
        "register": "",
        "dialogue_style": "",
        "rhetoric": "",
        "characters": [],
        "terms": [],
    }


def test_analyze_non_dict_llm_result() -> None:
    """LLM 回传非 dict（如 list/str）→ 归一化为 11 键空值，无垃圾键泄漏。"""
    client = _StubClient([[{"source": "テスト", "target": "測試"}]])
    agent = _analyzer(client)
    result = agent.analyze(_sample())
    assert result["characters"] == []
    assert result["terms"] == []
    assert "," not in result
    assert "" not in result
