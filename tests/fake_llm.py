"""测试用：按 agent 类型路由的 FakeClient handler，驱动整条流水线（离线）。"""

from __future__ import annotations

import json
import re


def _count_numbered(text: str) -> int:
    match = re.search(r"共 (\d+) 段", text)
    if match:
        return int(match.group(1))
    return len(re.findall(r"^\[(\d+)\]", text, re.MULTILINE))


def routing_handler(messages, tier, json_mode):
    system = messages[0]["content"]
    user = messages[-1]["content"]

    if "语言识别器" in system:
        return json.dumps({"language": "ja"}, ensure_ascii=False)

    if "逐章分析师" in system:
        # 逐章分析师复用书级身份片段（含「前期分析师」），须在「前期分析师」分支之前
        # 判定，否则会被书级分支误路由（返回书级 shape、无 style_note）。
        return json.dumps(
            {
                "characters": [{"source": "綾小路", "target": "绫小路", "gender": "男"}],
                "terms": [],
                "style_note": "本章节奏加快",
            },
            ensure_ascii=False,
        )

    if "前期分析师" in system:
        return json.dumps(
            {
                "genre": "校园",
                "tone": "冷峻",
                "style_guide": "克制",
                "characters": [{"source": "綾小路", "target": "绫小路", "gender": "男"}],
                "terms": [],
            },
            ensure_ascii=False,
        )

    if "标题翻译" in system:
        n = _count_numbered(user)
        return json.dumps({"titles": [f"标题{i}" for i in range(n)]}, ensure_ascii=False)

    if "文学翻译" in system:
        n = _count_numbered(user)
        return json.dumps({"translations": [f"译{i}" for i in range(n)]}, ensure_ascii=False)

    if "潤色编辑" in system or "润色编辑" in system:
        n = _count_numbered(user)
        return json.dumps({"polished": [f"润{i}" for i in range(n)]}, ensure_ascii=False)

    if "译文审校" in system:
        n = _count_numbered(user)
        return json.dumps(
            {
                "issues": [],
                "reviewed_segments": n,
                "complete": True,
            },
            ensure_ascii=False,
        )

    if "术语" in system and "抽取器" in system:
        # target 必须命中本批实际译文（deterministic 驗證）；假譯文為「译{i}」
        return json.dumps(
            {"terms": [{"source": "堀北", "target": "译0", "type": "人物", "gender": "女"}]},
            ensure_ascii=False,
        )

    if "回译译者" in system:
        n = _count_numbered(user)
        return json.dumps({"backtranslations": [f"逆{i}" for i in range(n)]}, ensure_ascii=False)

    if "保真度" in system:
        return json.dumps({"issues": []}, ensure_ascii=False)

    if "章节梗概员" in system:
        return "本章梗概：人物登场，情节推进。"

    if "全书概览员" in system:
        return "全书概览：主线与人物关系，整体基调。"

    return "{}" if json_mode else ""
