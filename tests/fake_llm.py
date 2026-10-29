"""测试用：按 agent 类型路由的 FakeClient handler，驱动整条流水线（离线）。"""

from __future__ import annotations

import json
import re


def _count_numbered(text: str) -> int:
    match = re.search(r"共 (\d+) (?:段|条)", text)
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

    if "逐角色高熵归并" in system:
        # 逐角色高熵归并（strong）：返回含 rich 欄位的单角色 entry。
        # 标记须用 merge prompt 的专有短语：digest 契约里的「逐角色的衣著…」會誤命中「逐角色」。
        # source 由 merge_character_bible 身份绑定覆盖，rich 欄位用于验证归并结果。
        return json.dumps(
            {
                "source": "綾小路",
                "target": "绫小路",
                "gender": "男",
                "human": "日本人",
                "age": "18岁",
                "sexual_excitation_cues": "视觉刺激",
                "sexual_inhibition_cues": "恋母",
                "sexual_desire_and_arousal": {
                    "spontaneous_desire": "有",
                    "responsive_desire": "有",
                },
                "illustrate_reference": {"hair": "长发", "body": "高挑"},
                "note": "冷静主角",
            },
            ensure_ascii=False,
        )

    if "canonical 归一提案" in system:
        # canonical 归一（strong）：真实书 source 集合 → gold fixture 簇；
        # 其余情况返回空提案（全部 source 保持 identity canonical）。
        user = messages[-1]["content"]
        if "波多江" in user:
            return json.dumps(
                {
                    "characters": {
                        "波多江秀一": {"aliases": ["波多江", "俺", "秀一"]},
                        "与野莉々子": {"aliases": ["与野", "莉々子", "莉々子ちゃん"]},
                        "大海渡幸代": {"aliases": ["大海渡女史", "大海渡幸代教授"]},
                        "柊木静音": {"aliases": ["柊木", "柊木さん", "静音", "静音さん"]},
                        "羽根田教授": {"aliases": ["羽根田", "羽根田先生"]},
                    },
                    "terms": {"全裸": {"aliases": ["全裸生活", "すっぽんぽん", "裸"]}},
                },
                ensure_ascii=False,
            )
        return json.dumps({"characters": {}, "terms": {}}, ensure_ascii=False)

    if "角色归并" in system:
        # 角色 MAJOR VOTING（strong）：返回含 rich 欄位的单角色 entry。
        # R3 follow-up：source 须与请求 canonical 一致（source-mismatch 閘），
        # 故從 user prompt 的【角色 canonical】行解析 requested source 並回傳。
        m = re.search(r"【角色 canonical】\s*\n\s*(\S+)", user)
        requested = m.group(1) if m else "波多江秀一"
        return json.dumps(
            {
                "source": requested,
                "target": "波多江秀一",
                "gender": "男",
                "human": "日本人",
                "age": "大学生",
                "sexual_excitation_cues": "视觉刺激",
                "sexual_inhibition_cues": "恋母",
                "sexual_desire_and_arousal": {
                    "spontaneous_desire": "有",
                    "responsive_desire": "有",
                },
                "illustrate_reference": {"hair": "长发", "body": "高挑"},
                "note": "冷静主角",
                "conflicts": [],
            },
            ensure_ascii=False,
        )

    if "术语多数投票归并" in system:
        # 术语 MAJOR VOTING（strong）：返回单术语 entry。
        # R3 follow-up：source 须与请求 canonical 一致，從【术语 canonical】行解析。
        m = re.search(r"【术语 canonical】\s*\n\s*(\S+)", user)
        requested = m.group(1) if m else "服食ウイルス"
        return json.dumps(
            {
                "source": requested,
                "target": "服食病毒",
                "reading": "",
                "type": "术语",
                "note": "多章出现术语",
                "conflicts": [],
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
        return json.dumps(
            {"polished": [{"i": i, "text": f"润{i}"} for i in range(n)]},
            ensure_ascii=False,
        )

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

    if "章節梗概員" in system:
        # 10-29 chapter-digest-contract-razor：備援同吃單一 digest 契約（JSON 兩欄）
        return json.dumps(
            {"digest": "本章梗概：人物登场，情节推进。",
             "state": {"綾小路": "关系推进；衣著未述。"}},
            ensure_ascii=False,
        )

    if "全书概览员" in system:
        return "全书概览：主线与人物关系，整体基调。"

    return "{}" if json_mode else ""
