"""Ticket 02 — dialog AI 預填（speaker/conf/status 寫入 Segment.meta）。

覆蓋：
- DialogAttributor agent：LLM 回傳 speaker+conf，低 conf → unresolved。
- 冪等：status=confirmed 段不被 AI 預填覆蓋。
- LLM 失敗回退（Agent 契約）：回預設值不中斷。
- 寫回經 runstore.save_chapter（原子寫）。
- 缺 meta 即 unresolved 路徑（舊行為）。
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from trans_novel.agents.dialog_attribution import DialogAttributor
from trans_novel.config import Config
from trans_novel.ingest.models import Chapter, Segment
from trans_novel.llm.providers.fake import FakeClient
from trans_novel.pipeline.runstore import RunStore


def _make_config() -> Config:
    return Config.from_dict(
        {
            "language": {"source": "ja", "target": "zh"},
            "llm": {
                "provider": "fake",
                "tiers": {
                    "strong": {"model": "p"},
                    "cheap": {"model": "f"},
                    "fast": {"model": "x"},
                },
            },
        }
    )


def _make_chapter(ci: int, n_segments: int) -> Chapter:
    """構建含 n_segments 個候選 text 段的章節（含「」引號 → 候選段，觸發 LLM 判定）。"""
    segments = []
    for i in range(n_segments):
        segments.append(
            Segment(
                index=i,
                source=f"「テスト文 {i}」",
                kind="text",
                meta={},
            )
        )
    return Chapter(index=ci, title=f"第{ci}章", segments=segments)


class TestDialogAttributor:
    """DialogAttributor agent 核心行為。"""

    def test_llm_success_writes_speaker_conf(self) -> None:
        """LLM 回傳 speaker+conf → 寫入 meta，status=auto。"""

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "attributions": [
                        {"index": 0, "speaker": "与野", "conf": 0.92},
                        {"index": 1, "speaker": "波多江", "conf": 0.85},
                        {"index": 2, "speaker": "与野", "conf": 0.55},
                    ],
                    "complete": True,
                },
                ensure_ascii=False,
            )

        cfg = _make_config()
        client = FakeClient(handler=handler)
        agent = DialogAttributor(client, cfg)
        chapter = _make_chapter(0, 3)
        attributions = agent.attribute_chapter(chapter)
        # 高 conf → auto；低 conf（< 0.7）→ unresolved
        assert attributions[0]["status"] == "auto"
        assert attributions[0]["speaker"] == "与野"
        assert attributions[1]["status"] == "auto"
        assert attributions[1]["speaker"] == "波多江"
        assert attributions[2]["status"] == "unresolved"  # conf=0.55 < 0.7
        assert attributions[2]["speaker"] == "与野"

    def test_llm_failure_fallback(self) -> None:
        """LLM 失敗 → 回退預設值（unresolved），不中斷管線。"""

        def handler(messages, tier, json_mode):
            raise RuntimeError("LLM timeout")

        cfg = _make_config()
        client = FakeClient(handler=handler)
        agent = DialogAttributor(client, cfg)
        chapter = _make_chapter(0, 2)
        attributions = agent.attribute_chapter(chapter)
        # 失敗時每段回退 unresolved
        for a in attributions:
            assert a["status"] == "unresolved"
            assert a["speaker"] is None

    def test_confidence_threshold(self) -> None:
        """conf >= 0.7 → auto；conf < 0.7 → unresolved。"""

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "attributions": [
                        {"index": 0, "speaker": "与野", "conf": 0.7},
                        {"index": 1, "speaker": "波多江", "conf": 0.69},
                    ],
                    "complete": True,
                },
                ensure_ascii=False,
            )

        cfg = _make_config()
        client = FakeClient(handler=handler)
        agent = DialogAttributor(client, cfg)
        chapter = _make_chapter(0, 2)
        attributions = agent.attribute_chapter(chapter)
        assert attributions[0]["status"] == "auto"
        assert attributions[1]["status"] == "unresolved"

    def test_null_or_nonstr_speaker_never_auto(self) -> None:
        """speaker=null/非字串/空串 → 一律 unresolved（status=auto 語義 = AI 預填了
        speaker；無 speaker + 高 conf 不得產出「auto 無歸屬」矛盾態）。"""

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "attributions": [
                        {"index": 0, "speaker": None, "conf": 0.95},
                        {"index": 1, "speaker": 123, "conf": 0.9},
                        {"index": 2, "speaker": "  ", "conf": 0.8},
                        {"index": 3, "speaker": "与野", "conf": 0.9},
                    ],
                    "complete": True,
                },
                ensure_ascii=False,
            )

        cfg = _make_config()
        client = FakeClient(handler=handler)
        agent = DialogAttributor(client, cfg)
        chapter = _make_chapter(0, 4)
        attributions = agent.attribute_chapter(chapter)
        assert attributions[0]["status"] == "unresolved"
        assert attributions[0]["speaker"] is None
        assert attributions[1]["status"] == "unresolved"
        assert attributions[1]["speaker"] is None
        assert attributions[2]["status"] == "unresolved"
        assert attributions[2]["speaker"] is None
        assert attributions[3]["status"] == "auto"
        assert attributions[3]["speaker"] == "与野"

    def test_large_chapter_subbatching(self) -> None:
        """大章（300 候選段）雙預算連續打包：段數上限 40 → ceil(300/40)=8 次 LLM 呼叫，
        全部段歸屬 auto，章序保留。"""
        import re

        from trans_novel.agents.dialog_attribution import MAX_SEGS_PER_BATCH

        def handler(messages, tier, json_mode):
            user = messages[1]["content"]
            # 候選段號在【待判定段號】行；本測試全段皆候選（含「」）
            indexes = [int(m) for m in re.findall(r"^(\d+):", user, re.M)]
            attrs = [{"index": i, "speaker": "与野", "conf": 0.9} for i in indexes]
            return json.dumps({"attributions": attrs, "complete": True}, ensure_ascii=False)

        cfg = _make_config()
        client = FakeClient(handler=handler)
        agent = DialogAttributor(client, cfg)
        chapter = Chapter(
            index=0,
            title="第0章",
            segments=[
                Segment(index=i, source=f"「テスト文 {i}」", kind="text", meta={})
                for i in range(300)
            ],
        )
        attributions = agent.attribute_chapter(chapter)

        # 8 次 LLM 呼叫（ceil(300/40) = 8）
        assert len(client.calls) == 8
        # 每批段數 ≤ MAX_SEGS_PER_BATCH（字元預算 1800 遠大於 40 短段，段數上限綁定）
        for call in client.calls:
            user = call["messages"][1]["content"]
            seg_count = len(re.findall(r"^\d+: ", user, re.M))
            assert seg_count <= MAX_SEGS_PER_BATCH
        # 全部 300 段歸屬 auto
        assert len(attributions) == 300
        assert all(a["status"] == "auto" for a in attributions)
        # 章序保留
        assert [a["index"] for a in attributions] == list(range(300))

    def test_index_drift_normalized(self) -> None:
        """index 漂移對齊 polisher 契約：bool 拒收（不撞鍵污染相鄰段）、
        float.is_integer() 無損轉 int、其他型別丟棄該條（unresolved 兜底）。"""

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "attributions": [
                        {"index": True, "speaker": "与野", "conf": 0.9},
                        {"index": 1.0, "speaker": "波多江", "conf": 0.9},
                        {"index": "2", "speaker": "柊木", "conf": 0.9},
                    ],
                    "complete": True,
                },
                ensure_ascii=False,
            )

        cfg = _make_config()
        client = FakeClient(handler=handler)
        agent = DialogAttributor(client, cfg)
        chapter = _make_chapter(0, 3)
        attributions = agent.attribute_chapter(chapter)
        # bool true 不撞鍵：seg1 由 float 1.0 無損命中
        assert attributions[1]["speaker"] == "波多江"
        assert attributions[1]["status"] == "auto"
        # "2"（字串）型別錯誤 → 該條丟棄 → seg2 unresolved 兜底
        assert attributions[2]["status"] == "unresolved"
        assert attributions[2]["speaker"] is None

    def test_term_quote_exclusion(self) -> None:
        """敘事中術語引號（「服を食う」）→ LLM 判 null（非發言段）。"""

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "attributions": [
                        {"index": 0, "speaker": None, "conf": 0.0},
                    ],
                    "complete": True,
                },
                ensure_ascii=False,
            )

        cfg = _make_config()
        client = FakeClient(handler=handler)
        agent = DialogAttributor(client, cfg)
        chapter = Chapter(
            index=0,
            title="第0章",
            segments=[
                Segment(
                    index=0,
                    source="「服を食う」というウイルスが蔓延している。",
                    kind="text",
                    meta={},
                ),
            ],
        )
        attributions = agent.attribute_chapter(chapter)
        assert attributions[0]["speaker"] is None
        assert attributions[0]["status"] == "unresolved"
        assert chapter.segments[0].meta["speaker"] is None
        assert chapter.segments[0].meta["status"] == "unresolved"

    def test_heading_exclusion(self) -> None:
        """【】標題段（含引號候選）→ LLM 判 null。"""

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "attributions": [
                        {"index": 0, "speaker": None, "conf": 0.0},
                    ],
                    "complete": True,
                },
                ensure_ascii=False,
            )

        cfg = _make_config()
        client = FakeClient(handler=handler)
        agent = DialogAttributor(client, cfg)
        chapter = Chapter(
            index=0,
            title="第0章",
            segments=[
                Segment(index=0, source="「【第3話】夜」", kind="text", meta={}),
            ],
        )
        attributions = agent.attribute_chapter(chapter)
        assert attributions[0]["speaker"] is None
        assert attributions[0]["status"] == "unresolved"

    def test_first_person_narration_exclusion(self) -> None:
        """第一人稱敘事（俺）非發言 → LLM 判 null。"""

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "attributions": [
                        {"index": 0, "speaker": None, "conf": 0.0},
                    ],
                    "complete": True,
                },
                ensure_ascii=False,
            )

        cfg = _make_config()
        client = FakeClient(handler=handler)
        agent = DialogAttributor(client, cfg)
        chapter = Chapter(
            index=0,
            title="第0章",
            segments=[
                Segment(index=0, source="「俺は思った」", kind="text", meta={}),
            ],
        )
        attributions = agent.attribute_chapter(chapter)
        assert attributions[0]["speaker"] is None
        assert attributions[0]["status"] == "unresolved"

    def test_out_of_range_index_dropped(self) -> None:
        """LLM 回傳非候選段號（index ∉ 候選集）→ 結構性反捏造，丟棄該條。
        非候選段（敘事）不寫入 speaker/conf/status meta。"""

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "attributions": [
                        {"index": 0, "speaker": "与野", "conf": 0.9},
                        {"index": 1, "speaker": "波多江", "conf": 0.9},
                        {"index": 2, "speaker": "波多江", "conf": 0.9},
                    ],
                    "complete": True,
                },
                ensure_ascii=False,
            )

        cfg = _make_config()
        client = FakeClient(handler=handler)
        agent = DialogAttributor(client, cfg)
        chapter = Chapter(
            index=0,
            title="第0章",
            segments=[
                Segment(index=0, source="与野「こんにちは」", kind="text", meta={}),
                Segment(index=1, source="教室は静かだった。", kind="text", meta={}),
                Segment(index=2, source="波多江「了解」", kind="text", meta={}),
            ],
        )
        attributions = agent.attribute_chapter(chapter)
        # 只有候選段（0、2）寫入 meta；非候選段 1（敘事）不寫入
        assert len(attributions) == 2
        assert attributions[0]["status"] == "auto"
        assert attributions[0]["speaker"] == "与野"
        assert attributions[1]["status"] == "auto"
        assert attributions[1]["speaker"] == "波多江"
        # 非候選段不寫入 speaker/conf/status
        assert "speaker" not in chapter.segments[1].meta
        assert "conf" not in chapter.segments[1].meta
        assert "status" not in chapter.segments[1].meta

    def test_omission_honored(self) -> None:
        """LLM 省略某候選段（未回傳該段）→ 該段 unresolved。"""

        def handler(messages, tier, json_mode):
            # 只回傳 index 0，省略 index 1
            return json.dumps(
                {
                    "attributions": [
                        {"index": 0, "speaker": "与野", "conf": 0.9},
                    ],
                    "complete": True,
                },
                ensure_ascii=False,
            )

        cfg = _make_config()
        client = FakeClient(handler=handler)
        agent = DialogAttributor(client, cfg)
        chapter = Chapter(
            index=0,
            title="第0章",
            segments=[
                Segment(index=0, source="与野「こんにちは」", kind="text", meta={}),
                Segment(index=1, source="波多江「了解」", kind="text", meta={}),
            ],
        )
        attributions = agent.attribute_chapter(chapter)
        assert attributions[0]["status"] == "auto"
        assert attributions[0]["speaker"] == "与野"
        assert attributions[1]["status"] == "unresolved"
        assert attributions[1]["speaker"] is None

    def test_dash_continuation_lower_conf(self) -> None:
        """行首 ── 廣播續段（批次邊界截斷）→ LLM 降 conf（<0.7）→ unresolved。"""

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "attributions": [
                        {"index": 0, "speaker": "与野", "conf": 0.5},
                    ],
                    "complete": True,
                },
                ensure_ascii=False,
            )

        cfg = _make_config()
        client = FakeClient(handler=handler)
        agent = DialogAttributor(client, cfg)
        chapter = Chapter(
            index=0,
            title="第0章",
            segments=[
                Segment(
                    index=0,
                    source="──（前文接續）与野「…（續）」",
                    kind="text",
                    meta={},
                ),
            ],
        )
        attributions = agent.attribute_chapter(chapter)
        # 行首 ── 是候選（_LEADING_DASH_RE 命中）；conf=0.5 < 0.7 → unresolved
        assert attributions[0]["status"] == "unresolved"
        assert attributions[0]["speaker"] == "与野"
        assert attributions[0]["conf"] == 0.5

    def test_zero_candidate_batch_zero_calls(self) -> None:
        """零候選批（全敘事段）→ 零 LLM 呼叫、零 attributions、零 meta 寫入。"""
        cfg = _make_config()
        client = FakeClient(
            handler=lambda m, t, j: json.dumps(
                {"attributions": [], "complete": True}, ensure_ascii=False
            )
        )
        agent = DialogAttributor(client, cfg)
        chapter = Chapter(
            index=0,
            title="第0章",
            segments=[
                Segment(index=0, source="教室は静かだった。", kind="text", meta={}),
                Segment(index=1, source="窓の外は雨だった。", kind="text", meta={}),
            ],
        )
        attributions = agent.attribute_chapter(chapter)
        # 全敘事段（無引號、無行首 ──）→ 零候選 → 零 LLM 呼叫
        assert len(client.calls) == 0
        # 非候選段不寫入 speaker/conf/status → attributions 為空
        assert len(attributions) == 0
        assert "speaker" not in chapter.segments[0].meta
        assert "conf" not in chapter.segments[0].meta
        assert "status" not in chapter.segments[0].meta
        assert "speaker" not in chapter.segments[1].meta

    def test_zh_quotes_are_candidates(self) -> None:
        """中文引號（“”/‘’）是候選段 → 觸發 LLM 判定並寫入 meta。"""

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "attributions": [
                        {"index": 0, "speaker": "与野", "conf": 0.9},
                        {"index": 1, "speaker": "波多江", "conf": 0.9},
                    ],
                    "complete": True,
                },
                ensure_ascii=False,
            )

        cfg = _make_config()
        client = FakeClient(handler=handler)
        agent = DialogAttributor(client, cfg)
        chapter = Chapter(
            index=0,
            title="第0章",
            segments=[
                Segment(index=0, source="与野“こんにちは”", kind="text", meta={}),
                Segment(index=1, source="波多江‘了解’", kind="text", meta={}),
                Segment(index=2, source="教室は静かだった。", kind="text", meta={}),
            ],
        )
        attributions = agent.attribute_chapter(chapter)
        assert len(client.calls) == 1
        assert attributions[0]["speaker"] == "与野"
        assert attributions[0]["status"] == "auto"
        assert attributions[1]["speaker"] == "波多江"
        assert "speaker" not in chapter.segments[2].meta

    def test_non_dialog_skips_meta_write_and_clears_stale_keys(self) -> None:
        """模型判非對話（non_dialog）→ 不寫 speaker/conf/status；舊 key 清除。

        未列 non_dialog 又缺 attributions 者（規則 5 省略/失敗）→ 沿用
        null + unresolved 回退，不靜默丟失。
        """

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "attributions": [
                        {"index": 0, "speaker": "与野", "conf": 0.9},
                    ],
                    "non_dialog": [1, 99],
                    "complete": True,
                },
                ensure_ascii=False,
            )

        cfg = _make_config()
        client = FakeClient(handler=handler)
        agent = DialogAttributor(client, cfg)
        chapter = Chapter(
            index=0,
            title="第0章",
            segments=[
                Segment(index=0, source="与野「こんにちは」", kind="text", meta={}),
                # 術語引用：舊 state 殘留 key，重跑須清除
                Segment(
                    index=1,
                    source="「服を食う」というウイルスが蔓延している。",
                    kind="text",
                    meta={"speaker": None, "conf": 0.9, "status": "unresolved"},
                ),
                # 候選但模型既未判定亦未列 non_dialog → 回退 unresolved
                Segment(index=2, source="波多江「了解」", kind="text", meta={}),
            ],
        )
        attributions = agent.attribute_chapter(chapter)
        assert attributions[0]["speaker"] == "与野"
        assert attributions[0]["status"] == "auto"
        # non_dialog 段：三鍵全無（舊 key 已清），且不入回傳清單
        assert "speaker" not in chapter.segments[1].meta
        assert "conf" not in chapter.segments[1].meta
        assert "status" not in chapter.segments[1].meta
        assert [a["index"] for a in attributions] == [0, 2]
        # 回退段：null + unresolved（non_dialog 的 99 非候選段號被忽略）
        assert attributions[1]["speaker"] is None
        assert attributions[1]["status"] == "unresolved"

    def test_narration_segment_gets_no_meta(self) -> None:
        """敘事段（非候選）不寫入 speaker/conf/status；既有 meta 其他鍵保留。"""

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "attributions": [
                        {"index": 0, "speaker": "与野", "conf": 0.9},
                    ],
                    "complete": True,
                },
                ensure_ascii=False,
            )

        cfg = _make_config()
        client = FakeClient(handler=handler)
        agent = DialogAttributor(client, cfg)
        chapter = Chapter(
            index=0,
            title="第0章",
            segments=[
                Segment(index=0, source="与野「こんにちは」", kind="text", meta={}),
                Segment(index=1, source="教室は静かだった。", kind="text", meta={"note": "既有 meta 鍵"}),
            ],
        )
        attributions = agent.attribute_chapter(chapter)
        # 候選段 0 寫入 meta
        assert attributions[0]["speaker"] == "与野"
        assert attributions[0]["status"] == "auto"
        # 敘事段 1 不寫入 speaker/conf/status，但保留既有 meta 鍵
        assert "speaker" not in chapter.segments[1].meta
        assert "conf" not in chapter.segments[1].meta
        assert "status" not in chapter.segments[1].meta
        assert chapter.segments[1].meta.get("note") == "既有 meta 鍵"

    def test_invalid_speaker_whitelist_rejects(self) -> None:
        """LLM 回傳不在 characters 白名單的 speaker（如 "unresolved"/"unknown"/捏造名）→ 置 None → unresolved。"""

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "attributions": [
                        {"index": 0, "speaker": "unresolved", "conf": 0.95},
                        {"index": 1, "speaker": "unknown", "conf": 0.9},
                        {"index": 2, "speaker": "与野", "conf": 0.9},
                        {"index": 3, "speaker": "捏造角色", "conf": 0.9},
                    ],
                    "complete": True,
                },
                ensure_ascii=False,
            )

        cfg = _make_config()
        client = FakeClient(handler=handler)
        agent = DialogAttributor(client, cfg)
        chapter = _make_chapter(0, 4)
        characters = [
            {"source": "与野", "aliases": ["与野さん"]},
            {"source": "波多江"},
        ]
        attributions = agent.attribute_chapter(chapter, characters)
        # "unresolved" 不在白名單 → speaker=None → unresolved
        assert attributions[0]["speaker"] is None
        assert attributions[0]["status"] == "unresolved"
        # "unknown" 不在白名單 → speaker=None → unresolved
        assert attributions[1]["speaker"] is None
        assert attributions[1]["status"] == "unresolved"
        # "与野" 在白名單 → auto
        assert attributions[2]["speaker"] == "与野"
        assert attributions[2]["status"] == "auto"
        # "捏造角色" 不在白名單 → speaker=None → unresolved
        assert attributions[3]["speaker"] is None
        assert attributions[3]["status"] == "unresolved"

    def test_speaker_alias_in_whitelist(self) -> None:
        """aliases 也在白名單：LLM 回傳 alias 名（如 "与野さん"）→ 合法 → auto。"""

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "attributions": [
                        {"index": 0, "speaker": "与野さん", "conf": 0.9},
                    ],
                    "complete": True,
                },
                ensure_ascii=False,
            )

        cfg = _make_config()
        client = FakeClient(handler=handler)
        agent = DialogAttributor(client, cfg)
        chapter = _make_chapter(0, 1)
        characters = [{"source": "与野", "aliases": ["与野さん"]}]
        attributions = agent.attribute_chapter(chapter, characters)
        assert attributions[0]["speaker"] == "与野さん"
        assert attributions[0]["status"] == "auto"

    def test_packing_respects_seg_cap(self) -> None:
        """段數上限打包：41 個短候選段 → 拆 2 批（40 + 1）。"""
        cfg = _make_config()
        client = FakeClient(
            handler=lambda m, t, j: json.dumps(
                {"attributions": [], "complete": True}, ensure_ascii=False
            )
        )
        agent = DialogAttributor(client, cfg)
        chapter = Chapter(
            index=0,
            title="第0章",
            segments=[
                Segment(index=i, source=f"「短{i}」", kind="text", meta={}) for i in range(41)
            ],
        )
        agent.attribute_chapter(chapter)
        # 41 段 / 40 上限 → 2 批（40 + 1）
        assert len(client.calls) == 2

    def test_packing_respects_char_budget(self) -> None:
        """字元預算打包：99 字候選段 × 40 段，dialog 預算 1800 → 每批 18 段 → 3 批。"""
        cfg = _make_config()
        cfg.segment.dialog_max_chars_per_batch = 1800
        client = FakeClient(
            handler=lambda m, t, j: json.dumps(
                {"attributions": [], "complete": True}, ensure_ascii=False
            )
        )
        agent = DialogAttributor(client, cfg)
        chapter = Chapter(
            index=0,
            title="第0章",
            segments=[
                Segment(index=i, source="「" + "x" * 97 + "」", kind="text", meta={})
                for i in range(40)
            ],
        )
        agent.attribute_chapter(chapter)
        # 每段 99 字；18 段 = 1782 ≤ 1800，19 段 = 1881 > 1800 → 每批 18 段
        # 40 段 / 18 → 3 批（18 + 18 + 4）
        assert len(client.calls) == 3

    def test_truncation_splits_batch_and_recovers(self) -> None:
        """OutputTruncationError 時對半拆小重試：大章截斷不整批丟失。"""
        import re

        from trans_novel.llm.errors import OutputTruncationError

        def handler(messages, tier, json_mode):
            user = messages[1]["content"]
            seg_count = len(re.findall(r"^\d+: ", user, re.M))
            if seg_count > 5:
                raise OutputTruncationError(stage="DialogAttributor", tier=tier, completion_tokens=4096)
            indexes = [int(m) for m in re.findall(r"^(\d+):", user, re.M)]
            return json.dumps(
                {
                    "attributions": [
                        {"index": i, "speaker": "与野", "conf": 0.9} for i in indexes
                    ],
                    "complete": True,
                },
                ensure_ascii=False,
            )

        cfg = _make_config()
        client = FakeClient(handler=handler)
        agent = DialogAttributor(client, cfg)
        chapter = Chapter(
            index=0,
            title="第0章",
            segments=[
                Segment(index=i, source=f"「テスト文 {i}」", kind="text", meta={})
                for i in range(10)
            ],
        )
        attributions = agent.attribute_chapter(chapter)
        # 10 段全 auto（拆小重試恢復，非整批丟失）
        assert len(attributions) == 10
        assert all(a["status"] == "auto" for a in attributions)
        assert all(a["speaker"] == "与野" for a in attributions)
        # 首次 10 段批截斷 → 拆成 5+5 → 共 3 次 LLM 呼叫（1 截斷 + 2 子批）
        assert len(client.calls) == 3


class TestDialogPrefillPipeline:
    """管線層：冪等 + 寫回 + confirmed 不覆蓋。"""

    def test_prefill_writes_meta_and_saves_chapter(self) -> None:
        """預填寫入 meta 並經 save_chapter 落盤。"""

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "attributions": [
                        {"index": 0, "speaker": "与野", "conf": 0.9},
                        {"index": 1, "speaker": "波多江", "conf": 0.8},
                    ],
                    "complete": True,
                },
                ensure_ascii=False,
            )

        cfg = _make_config()
        client = FakeClient(handler=handler)
        agent = DialogAttributor(client, cfg)

        with tempfile.TemporaryDirectory() as tmp:
            store = RunStore(tmp)
            chapter = _make_chapter(0, 2)
            # 預填
            agent.attribute_chapter(chapter)
            # 寫回
            store.save_chapter(chapter)
            # 讀回驗證
            loaded = store.load_chapter(0)
            assert loaded.segments[0].meta["speaker"] == "与野"
            assert loaded.segments[0].meta["status"] == "auto"
            assert loaded.segments[0].meta["conf"] == 0.9
            assert loaded.segments[1].meta["speaker"] == "波多江"
            assert loaded.segments[1].meta["status"] == "auto"

    def test_confirmed_not_overwritten(self) -> None:
        """status=confirmed 段不被 AI 預填覆蓋（冪等）。"""

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "attributions": [
                        {"index": 0, "speaker": "与野", "conf": 0.9},
                        {"index": 1, "speaker": "波多江", "conf": 0.8},
                    ],
                    "complete": True,
                },
                ensure_ascii=False,
            )

        cfg = _make_config()
        client = FakeClient(handler=handler)
        agent = DialogAttributor(client, cfg)

        chapter = _make_chapter(0, 2)
        # 模擬人工 confirmed
        chapter.segments[1].meta = {"speaker": "柊木", "conf": 1.0, "status": "confirmed"}
        agent.attribute_chapter(chapter)
        # confirmed 段不被覆蓋
        assert chapter.segments[1].meta["speaker"] == "柊木"
        assert chapter.segments[1].meta["status"] == "confirmed"
        # auto 段被預填
        assert chapter.segments[0].meta["speaker"] == "与野"
        assert chapter.segments[0].meta["status"] == "auto"

    def test_missing_meta_is_unresolved_path(self) -> None:
        """舊 state 缺 meta → 視為 unresolved 路徑（管線不崩潰）。"""

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "attributions": [
                        {"index": 0, "speaker": "与野", "conf": 0.9},
                    ],
                    "complete": True,
                },
                ensure_ascii=False,
            )

        cfg = _make_config()
        client = FakeClient(handler=handler)
        agent = DialogAttributor(client, cfg)

        with tempfile.TemporaryDirectory() as tmp:
            store = RunStore(tmp)
            # 舊 state：segment 無 meta（meta={} 預設）
            chapter = _make_chapter(0, 1)
            agent.attribute_chapter(chapter)
            store.save_chapter(chapter)
            loaded = store.load_chapter(0)
            assert loaded.segments[0].meta["status"] == "auto"


class TestDialogPrefillPipelineHook:
    """管線掛鉤（02 驗收）：build() 後 segment.meta 帶 speaker/conf/status。

    票 02 交了 DialogAttributor agent，但全倉零調用者——prepare 路徑沒掛鉤。
    本測試驗證 UnderstandingService.build() 在存章後自動預填對話歸屬。
    """

    def test_build_prefills_dialog_meta(self) -> None:
        """build() 預填對話歸屬：prepare 後 segment.meta 帶 speaker/conf/status。"""
        import json as _json

        from tests.fake_llm import routing_handler
        from trans_novel.ingest.models import Document
        from trans_novel.pipeline.orchestrator import Orchestrator
        from trans_novel.pipeline.understanding import UnderstandingService

        def handler(messages, tier, json_mode):
            system = messages[0]["content"]
            if "歸屬專家" in system:
                return _json.dumps(
                    {
                        "attributions": [
                            {"index": 0, "speaker": "与野", "conf": 0.9},
                            {"index": 1, "speaker": "波多江", "conf": 0.85},
                        ],
                        "complete": True,
                    },
                    ensure_ascii=False,
                )
            return routing_handler(messages, tier, json_mode)

        with tempfile.TemporaryDirectory() as d:
            state_dir = os.path.join(d, "state")
            cfg = Config.from_dict(
                {
                    "language": {"source": "ja", "target": "zh"},
                    "llm": {
                        "provider": "fake",
                        "tiers": {
                            "strong": {"model": "p"},
                            "cheap": {"model": "f"},
                            "fast": {"model": "q"},
                        },
                    },
                    "paths": {"state_dir": state_dir},
                }
            )
            store = RunStore(state_dir)
            # 1 個敘事章（≥1000 字，非 meta），2 個 text 段
            doc = Document(
                title="t",
                source_lang="ja",
                target_lang="zh",
                fmt="txt",
                chapters=[
                    Chapter(
                        index=0,
                        title="",
                        segments=[
                            Segment(index=0, source="「" + "叙" * 598 + "」", kind="text", meta={}),
                            Segment(index=1, source="「" + "対" * 598 + "」", kind="text", meta={}),
                        ],
                    )
                ],
            )
            manifest = store.stage_document(doc)
            store.save_manifest(manifest)
            store.save_analysis(
                {"characters": [{"source": "与野"}, {"source": "波多江"}], "terms": []}
            )
            client = FakeClient(handler=handler)
            orch = Orchestrator(cfg, client=client)
            svc = UnderstandingService(orch._runtime)
            svc.build(store)

            ch = store.load_chapter(0)
            assert ch.segments[0].meta["speaker"] == "与野"
            assert ch.segments[0].meta["status"] == "auto"
            assert ch.segments[1].meta["speaker"] == "波多江"
            assert ch.segments[1].meta["status"] == "auto"

    def test_build_prefill_idempotent_rerun(self) -> None:
        """指紋驅動 re-entry：重跑 build() 時，指紋未變但段為 auto（非 confirmed/mixed）→ 重跑。

        新語意：只有「指紋未變 + 全段 confirmed/mixed」才跳過；
        auto 段在指紋未變時仍會重跑（attribute_chapter 內部跳過 confirmed/mixed 段，
        重算 auto 段）。
        """
        import json as _json

        from tests.fake_llm import routing_handler
        from trans_novel.ingest.models import Document
        from trans_novel.pipeline.orchestrator import Orchestrator
        from trans_novel.pipeline.understanding import UnderstandingService

        calls = {"dialog": 0}

        def handler(messages, tier, json_mode):
            system = messages[0]["content"]
            if "歸屬專家" in system:
                calls["dialog"] += 1
                return _json.dumps(
                    {
                        "attributions": [
                            {"index": 0, "speaker": "与野", "conf": 0.9},
                            {"index": 1, "speaker": "波多江", "conf": 0.85},
                        ],
                        "complete": True,
                    },
                    ensure_ascii=False,
                )
            return routing_handler(messages, tier, json_mode)

        with tempfile.TemporaryDirectory() as d:
            state_dir = os.path.join(d, "state")
            cfg = Config.from_dict(
                {
                    "language": {"source": "ja", "target": "zh"},
                    "llm": {
                        "provider": "fake",
                        "tiers": {
                            "strong": {"model": "p"},
                            "cheap": {"model": "f"},
                            "fast": {"model": "q"},
                        },
                    },
                    "paths": {"state_dir": state_dir},
                }
            )
            store = RunStore(state_dir)
            doc = Document(
                title="t",
                source_lang="ja",
                target_lang="zh",
                fmt="txt",
                chapters=[
                    Chapter(
                        index=0,
                        title="",
                        segments=[
                            Segment(index=0, source="「" + "叙" * 598 + "」", kind="text", meta={}),
                            Segment(index=1, source="「" + "対" * 598 + "」", kind="text", meta={}),
                        ],
                    )
                ],
            )
            manifest = store.stage_document(doc)
            store.save_manifest(manifest)
            store.save_analysis(
                {"characters": [{"source": "与野"}, {"source": "波多江"}], "terms": []}
            )
            client = FakeClient(handler=handler)
            orch = Orchestrator(cfg, client=client)
            svc = UnderstandingService(orch._runtime)

            svc.build(store)
            first_dialog_calls = calls["dialog"]
            assert first_dialog_calls == 1  # 首次預填 1 次

            # 指紋未變但段為 auto（非 confirmed/mixed）→ 重跑（attribute_chapter 重算 auto 段）
            svc.build(store)
            assert calls["dialog"] == 2  # 重跑 1 次（auto 段重算）

            ch = store.load_chapter(0)
            assert ch.segments[0].meta["status"] == "auto"

    def test_build_prefill_partial_auto_skips_chapter(self) -> None:
        """指紋驅動 re-entry：seg0=auto、seg1=unresolved 時，指紋未變但非全段
        confirmed/mixed → 重跑（attribute_chapter 重算 auto/unresolved 段，unresolved 段保留）。"""
        import json as _json

        from tests.fake_llm import routing_handler
        from trans_novel.ingest.models import Document
        from trans_novel.pipeline.orchestrator import Orchestrator
        from trans_novel.pipeline.understanding import UnderstandingService

        calls = {"dialog": 0}

        def handler(messages, tier, json_mode):
            system = messages[0]["content"]
            if "歸屬專家" in system:
                calls["dialog"] += 1
                # 只回 seg0（高 conf auto）；seg1 無回執 → unresolved
                return _json.dumps(
                    {
                        "attributions": [{"index": 0, "speaker": "与野", "conf": 0.9}],
                        "complete": True,
                    },
                    ensure_ascii=False,
                )
            return routing_handler(messages, tier, json_mode)

        with tempfile.TemporaryDirectory() as d:
            state_dir = os.path.join(d, "state")
            cfg = Config.from_dict(
                {
                    "language": {"source": "ja", "target": "zh"},
                    "llm": {
                        "provider": "fake",
                        "tiers": {
                            "strong": {"model": "p"},
                            "cheap": {"model": "f"},
                            "fast": {"model": "q"},
                        },
                    },
                    "paths": {"state_dir": state_dir},
                }
            )
            store = RunStore(state_dir)
            doc = Document(
                title="t",
                source_lang="ja",
                target_lang="zh",
                fmt="txt",
                chapters=[
                    Chapter(
                        index=0,
                        title="",
                        segments=[
                            Segment(index=0, source="「" + "叙" * 598 + "」", kind="text", meta={}),
                            Segment(index=1, source="「" + "対" * 598 + "」", kind="text", meta={}),
                        ],
                    )
                ],
            )
            manifest = store.stage_document(doc)
            store.save_manifest(manifest)
            store.save_analysis({"characters": [{"source": "与野"}], "terms": []})
            client = FakeClient(handler=handler)
            orch = Orchestrator(cfg, client=client)
            svc = UnderstandingService(orch._runtime)

            svc.build(store)
            assert calls["dialog"] == 1
            ch = store.load_chapter(0)
            assert ch.segments[0].meta["status"] == "auto"
            assert ch.segments[1].meta["status"] == "unresolved"

            # 指紋未變但非全段 confirmed/mixed → 重跑（auto 段重算，unresolved 段保留）
            svc.build(store)
            assert calls["dialog"] == 2
            ch = store.load_chapter(0)
            assert ch.segments[1].meta["status"] == "unresolved"


class TestPromptTemplates:
    """prompt 模板存在性。"""

    def test_dialog_attribution_prompts_exist(self) -> None:
        from trans_novel.agents import prompts as prompts_mod

        system = prompts_mod.render("dialog_attribution_system", src="ja", tgt="zh_TW")
        assert "說話人" in system or "speaker" in system
        roster = json.dumps(
            [
                {
                    "source": "与野",
                    "aliases": ["与野さん"],
                    "pragmatics": {"tenor": "平輩、近距離", "target_voice": "自然口語"},
                }
            ],
            ensure_ascii=False,
        )
        user = prompts_mod.render(
            "dialog_attribution_user",
            src="ja",
            tgt="zh_TW",
            roster=roster,
            chapter_digest="本章及前章梗概",
            batch_text="0: 「テスト文 0」\n1: 「テスト文 1」",
            judge_ranges="0, 1",
        )
        assert "テスト文 0" in user
        assert "与野" in user
        assert "0, 1" in user
        assert "本章及前章梗概" in user
        assert "与野さん" in user


class TestVoiceprintDeterministic:
    """voiceprint 確定性邏輯（roster builder / X-NER attrs 解析 / preflight split）。"""

    def test_roster_block_source_only(self) -> None:
        """roster 壓縮為僅 source 欄位（09-17-speaker-null-bug 修復）。"""
        from trans_novel.agents.dialog_attribution import _roster_block

        characters = [
            {
                "source": "与野",
                "target": "与野",
                "reading": "よしの",
                "aliases": ["与野さん"],
                "gender": "男",
                "human": "是",
                "age": "28",
                "note": "鑑別點",
                "pragmatics": {
                    "tenor": "平輩、近距離",
                    "deixis": "我/你",
                    "stance": "直率",
                    "act": "低緩和",
                    "modality": "確定性中",
                    "register": "口語",
                    "target_voice": "自然口語",
                },
                "sexual_excitation_cues": "…",
                "sexual_inhibition_cues": "…",
                "sexual_desire_and_arousal": {},
                "first_chapter": 0,
                "illustrate_reference": "第3章插圖",
            }
        ]
        block = _roster_block(characters)
        parsed = json.loads(block)
        assert parsed[0]["source"] == "与野"
        assert set(parsed[0].keys()) == {"source"}

    def test_roster_block_source_only_no_pragmatics(self) -> None:
        """pragmatics 不再注入 roster（僅 source）。"""
        from trans_novel.agents.dialog_attribution import _roster_block

        characters = [
            {
                "source": "波多江",
                "pragmatics": {"tenor": "不明（本章截斷）", "target_voice": "未知"},
            }
        ]
        parsed = json.loads(_roster_block(characters))
        assert parsed[0]["source"] == "波多江"
        assert set(parsed[0].keys()) == {"source"}

    def test_roster_block_empty(self) -> None:
        from trans_novel.agents.dialog_attribution import _roster_block

        assert _roster_block(None) == "（無角色表）"
        assert _roster_block([]) == "（無角色表）"

    def test_preflight_within_budget(self) -> None:
        from trans_novel.agents.dialog_attribution import _preflight_split

        segs = [Segment(index=i, source="「短」", kind="text", meta={}) for i in range(4)]
        sub = _preflight_split(segs, 1800, "（無角色表）", "", "ja")
        assert sub == [segs]

    def test_preflight_split_over_budget(self) -> None:
        from trans_novel.agents.dialog_attribution import _preflight_split

        # 小 roster + 長段使本批 eff 超預算 → 拆小 batch（每候選段自身必留）
        segs = [
            Segment(index=i, source="「" + "x" * 600 + "」", kind="text", meta={})
            for i in range(4)
        ]
        sub = _preflight_split(segs, 1800, "（無角色表）", "", "ja")
        assert sub is not None
        assert len(sub) > 1
        flat = [s for b in sub for s in b]
        assert [s.index for s in flat] == [s.index for s in segs]

    def test_preflight_single_segment_over_budget_aborts(self) -> None:
        from trans_novel.agents.dialog_attribution import _preflight_split

        segs = [
            Segment(index=0, source="「" + "x" * 2000 + "」", kind="text", meta={})
        ]
        assert _preflight_split(segs, 1800, "（無角色表）", "", "ja") is None

    def test_preflight_fixed_overhead_exceeds_budget_aborts(self) -> None:
        """固定開銷（roster+digest）自身超預算 → 中止（available<=0 路徑）。"""
        from trans_novel.agents.dialog_attribution import _preflight_split

        segs = [Segment(index=i, source="「短」", kind="text", meta={}) for i in range(2)]
        big_roster = "x" * 1800
        assert _preflight_split(segs, 1800, big_roster, "", "ja") is None


class TestExtractBatchPersons(unittest.TestCase):
    """_extract_batch_persons 各分支測試。"""

    def _chars(self):
        return [
            {"source": "柊木静音", "aliases": ["静音さん"], "gender": "female",
             "pragmatics": {"deixis": "自稱「私」", "target_voice": "口語短句", "register": "口語"}},
            {"source": "波多江秀一", "aliases": ["秀一くん"], "gender": "male",
             "pragmatics": {"deixis": "自稱「俺」", "target_voice": "自然口語", "register": "口語"}},
            {"source": "与野莉々子", "aliases": [], "gender": "female",
             "pragmatics": {}},
        ]

    def test_hit_person_tag_returns_subset(self) -> None:
        """X-NER PERSON 標籤命中 → 回傳子集。"""
        from trans_novel.agents.dialog_attribution import _extract_batch_persons
        segs = [
            Segment(index=0, source="「<X-NER type=\"PERSON/FEMALE\" alias-to=\"柊木静音\">静音さん</X-NER>」", kind="text", meta={}),
        ]
        chars = self._chars()
        result = _extract_batch_persons(segs, chars)
        # 只應命中 柊木静音（alias 静音さん 命中）
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["source"], "柊木静音")

    def test_non_person_type_ignored(self) -> None:
        """非 PERSON 型別（如 LOCATION）忽略 → 回傳全量。"""
        from trans_novel.agents.dialog_attribution import _extract_batch_persons
        segs = [
            Segment(index=0, source="「<X-NER type=\"LOCATION\">東京</X-NER>」", kind="text", meta={}),
        ]
        chars = self._chars()
        result = _extract_batch_persons(segs, chars)
        self.assertEqual(len(result), len(chars))

    def test_no_tags_returns_full(self) -> None:
        """無 X-NER 標籤 → 回傳全量 characters。"""
        from trans_novel.agents.dialog_attribution import _extract_batch_persons
        segs = [
            Segment(index=0, source="「こんにちは」", kind="text", meta={}),
        ]
        chars = self._chars()
        result = _extract_batch_persons(segs, chars)
        self.assertEqual(len(result), len(chars))

    def test_empty_subset_falls_back_to_full(self) -> None:
        """X-NER PERSON 標籤存在但無匹配角色 → 回傳全量。"""
        from trans_novel.agents.dialog_attribution import _extract_batch_persons
        segs = [
            Segment(index=0, source="「<X-NER type=\"PERSON\" alias-to=\"不存在的角色\">某人</X-NER>」", kind="text", meta={}),
        ]
        chars = self._chars()
        result = _extract_batch_persons(segs, chars)
        # 無匹配 → 回傳全量
        self.assertEqual(len(result), len(chars))


class TestRosterBlockFields(unittest.TestCase):
    """_roster_block fields 參數 + 未知占位過濾測試。"""

    def test_fields_filtering(self) -> None:
        from trans_novel.agents.dialog_attribution import _roster_block
        chars = [
            {"source": "柊木静音", "aliases": ["静音さん"], "gender": "female",
             "pragmatics": {"deixis": "自稱「私」", "target_voice": "口語短句", "register": "口語"}},
            {"source": "波多江秀一", "aliases": ["秀一くん"], "gender": "male",
             "pragmatics": {"deixis": "自稱「俺」", "target_voice": "自然口語", "register": "口語"}},
        ]
        # 預設 source-only
        block = _roster_block(chars)
        self.assertIn("柊木静音", block)
        self.assertNotIn("aliases", block)
        # 含辨別欄位
        block2 = _roster_block(chars, fields=("source", "aliases", "gender", "deixis", "target_voice", "register"))
        self.assertIn("aliases", block2)
        self.assertIn("gender", block2)
        self.assertIn("deixis", block2)
        self.assertIn("target_voice", block2)
        self.assertIn("register", block2)

    def test_unknown_placeholder_filtered(self) -> None:
        """未知占位（空白/不明/未知）不注入。"""
        from trans_novel.agents.dialog_attribution import _roster_block
        chars = [
            {"source": "A", "aliases": ["a1"], "gender": "不明",
             "pragmatics": {"deixis": "未知", "target_voice": "  ", "register": "口語"}},
        ]
        block = _roster_block(chars, fields=("source", "aliases", "gender", "deixis", "target_voice", "register"))
        self.assertIn("A", block)
        self.assertIn("a1", block)
        self.assertNotIn("不明", block)
        self.assertNotIn("未知", block)
        # target_voice="  "（空白）應被過濾
        self.assertNotIn('"target_voice"', block)
        self.assertIn("口語", block)


class TestPerSubRosterPreflight(unittest.TestCase):
    """per-sub roster preflight 整合測試。"""

    def test_sub_batch_recomputes_roster(self) -> None:
        """split 後每 sub 重算子集＋roster（禁 parent-batch roster 一套到底）。"""
        from trans_novel.agents.dialog_attribution import _extract_batch_persons, _roster_block
        chars = [
            {"source": "柊木静音", "aliases": ["静音さん"], "gender": "female",
             "pragmatics": {"deixis": "自稱「私」", "target_voice": "口語短句", "register": "口語"}},
            {"source": "波多江秀一", "aliases": ["秀一くん"], "gender": "male",
             "pragmatics": {"deixis": "自稱「俺」", "target_voice": "自然口語", "register": "口語"}},
        ]
        # 模擬 parent batch 含兩個不同 X-NER PERSON 標籤
        parent_segs = [
            Segment(index=0, source="「<X-NER type=\"PERSON/FEMALE\" alias-to=\"柊木静音\">静音さん</X-NER>」", kind="text", meta={}),
            Segment(index=1, source="「<X-NER type=\"PERSON\" alias-to=\"波多江秀一\">秀一くん</X-NER>」", kind="text", meta={}),
        ]
        # parent 級 roster
        parent_subset = _extract_batch_persons(parent_segs, chars)
        self.assertEqual(len(parent_subset), 2)
        # sub-batch 0：只含 柊木静音 標籤 → 子集應只有 1 角色
        sub0 = [parent_segs[0]]
        sub0_subset = _extract_batch_persons(sub0, chars)
        self.assertEqual(len(sub0_subset), 1)
        self.assertEqual(sub0_subset[0]["source"], "柊木静音")
        sub0_roster = _roster_block(sub0_subset, fields=("source", "aliases", "gender", "deixis", "target_voice", "register"))
        # sub-batch 1：只含 波多江秀一 標籤 → 子集應只有 1 角色
        sub1 = [parent_segs[1]]
        sub1_subset = _extract_batch_persons(sub1, chars)
        self.assertEqual(len(sub1_subset), 1)
        self.assertEqual(sub1_subset[0]["source"], "波多江秀一")
        sub1_roster = _roster_block(sub1_subset, fields=("source", "aliases", "gender", "deixis", "target_voice", "register"))
        # 各 sub 的 roster 不同（per-sub 重算）
        self.assertNotEqual(sub0_roster, sub1_roster)


class TestDialogSourceLanguagePropagation(unittest.TestCase):
    """回歸：apply_language 未涵蓋 dialog_attributor 導致全書 0 歸屬。

    現場證據（state/全裸が合法の…）：`llm_response` 全書無 dialog stage、
    `dialog_prefill` 60 章皆 `segments=0`、3036 段 `meta.status` 全 None，
    但 `dialog_fingerprint` 已蓋章 → 永久不再重入。
    根因：`Agent.__init__` 綁 `self.src = config.source_lang`（config 為 `auto`），
    `apply_language` 更新 8 個 agent 卻漏了 `dialog_attributor`，
    而 `_is_candidate` 對 `src != "ja"` 直接回 False → 零候選 → 零 LLM。
    """

    def _cfg(self, source: str) -> Config:
        return Config.from_dict(
            {
                "language": {"source": source, "target": "zh"},
                "llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}},
            }
        )

    def test_apply_language_covers_every_agent_holding_src(self) -> None:
        """不變量：runtime 持有的每個 Agent 都必須被 apply_language 更新 src。

        以屬性掃描而非硬列清單，避免日後新增 agent 再次漏接。
        """
        from trans_novel.agents.base import Agent
        from trans_novel.pipeline.runtime import PipelineRuntime

        cfg = self._cfg("auto")
        runtime = PipelineRuntime(cfg, client=FakeClient(handler=None))
        runtime.apply_language("ja")

        agents = {name: obj for name, obj in vars(runtime).items() if isinstance(obj, Agent)}
        self.assertIn("dialog_attributor", agents, "runtime 應持有 dialog_attributor")
        stale = {name: obj.src for name, obj in agents.items() if obj.src != "ja"}
        self.assertEqual(stale, {}, "apply_language 漏更新 agent 的 src")

    def test_dialog_attributes_when_language_is_autodetected(self) -> None:
        """source=auto 的書，窗口解析出 ja 後對話歸屬必須真的送出並寫回。"""
        from tests.fake_llm import routing_handler
        from trans_novel.ingest.models import Document
        from trans_novel.pipeline.orchestrator import Orchestrator
        from trans_novel.pipeline.understanding import UnderstandingService

        seen: list[str] = []

        def handler(messages, tier, json_mode):
            if "歸屬專家" in messages[0]["content"]:
                seen.append(messages[-1]["content"])
                return json.dumps(
                    {"attributions": [{"index": 0, "speaker": "与野", "conf": 0.9}], "complete": True},
                    ensure_ascii=False,
                )
            return routing_handler(messages, tier, json_mode)

        with tempfile.TemporaryDirectory() as d:
            store = RunStore(d)
            doc = Document(
                title="t",
                source_lang="ja",
                target_lang="zh",
                fmt="txt",
                chapters=[
                    Chapter(
                        index=0,
                        title="",
                        segments=[
                            Segment(index=0, source="「" + "叙" * 598 + "」", kind="text", meta={}),
                            Segment(index=1, source="対" * 600, kind="text", meta={}),
                        ],
                    )
                ],
            )
            manifest = store.stage_document(doc)
            store.save_manifest(manifest)
            store.save_analysis({"characters": [{"source": "与野"}], "terms": []})

            orch = Orchestrator(self._cfg("auto"), client=FakeClient(handler=handler))
            # 生產路徑：activate() 會把解析到的語言套進 config 與各 agent
            orch._preparation.activate(store)
            UnderstandingService(orch._runtime).build(store)

            self.assertTrue(seen, "對話歸屬必須實際送出（src 已解析為 ja）")
            ch = store.load_chapter(0)
            self.assertEqual(ch.segments[0].meta["status"], "auto")
            self.assertEqual(ch.segments[0].meta["speaker"], "与野")

    def test_dialog_fingerprint_tracks_agent_src(self) -> None:
        """指紋須含 agent 實際 src：src 分岔造成的空跑不得被永久視為完成。"""
        from tests.fake_llm import routing_handler
        from trans_novel.ingest.models import Document
        from trans_novel.pipeline.orchestrator import Orchestrator
        from trans_novel.pipeline.understanding import UnderstandingService

        def handler(messages, tier, json_mode):
            if "歸屬專家" in messages[0]["content"]:
                return json.dumps({"attributions": [], "complete": True}, ensure_ascii=False)
            return routing_handler(messages, tier, json_mode)

        with tempfile.TemporaryDirectory() as d:
            store = RunStore(d)
            doc = Document(
                title="t",
                source_lang="ja",
                target_lang="zh",
                fmt="txt",
                chapters=[
                    Chapter(
                        index=0,
                        title="",
                        segments=[
                            Segment(index=0, source="「" + "叙" * 598 + "」", kind="text", meta={}),
                            Segment(index=1, source="対" * 600, kind="text", meta={}),
                        ],
                    )
                ],
            )
            manifest = store.stage_document(doc)
            store.save_manifest(manifest)
            store.save_analysis({"characters": [{"source": "与野"}], "terms": []})

            orch = Orchestrator(self._cfg("ja"), client=FakeClient(handler=handler))
            svc = UnderstandingService(orch._runtime)
            svc.build(store)
            fp_before = store.load_chapter(0).meta.get("dialog_fingerprint")
            self.assertIsNotNone(fp_before)

            # 模擬舊狀態：agent src 曾是未解析的 auto → 指紋必須失配，允許重入
            orch._runtime.dialog_attributor.src = "auto"
            svc.build(store)
            self.assertNotEqual(
                store.load_chapter(0).meta.get("dialog_fingerprint"),
                fp_before,
                "agent src 變更必須使對話指紋失效",
            )


if __name__ == "__main__":
    unittest.main()
