"""审校 / 润色 / 回译抽检 测试（离线）。"""

from __future__ import annotations

import json
import unittest

from trans_novel.agents.polisher import Polisher, PolisherError
from trans_novel.agents.reviewer import BackTranslator, Reviewer, ReviewOutputError
from trans_novel.config import Config
from trans_novel.llm.providers.fake import FakeClient


def _cfg():
    return Config.from_dict(
        {
            "language": {"source": "ja", "target": "zh"},
            "llm": {
                "provider": "fake",
                "tiers": {"strong": {"model": "p"}, "cheap": {"model": "f"}},
            },
        }
    )


def _review_response(issues, count):
    return json.dumps(
        {
            "issues": issues,
            "reviewed_segments": count,
            "complete": True,
        },
        ensure_ascii=False,
    )


class TestReviewer(unittest.TestCase):
    def test_review_reports_issues(self):
        issues = [
            {
                "index": 0,
                "type": "missing",
                "detail": "漏了后半句",
                "suggestion": "补译后半句",
            },
            {
                "index": 1,
                "type": "terminology",
                "detail": "人名译法不符",
                "suggestion": "改用术语表译名",
            },
        ]
        client = FakeClient(handler=lambda m, t, j: _review_response(issues, 2))
        r = Reviewer(client, _cfg())
        out = r.review(["あ", "い"], ["甲", "乙"])
        self.assertEqual(len(out), 2)
        self.assertEqual(client.calls[-1]["tier"], "cheap")  # 语义比对属判断类任务（G2），落 cheap 档

    def test_reviewer_drops_fields_outside_the_initial_issue_contract(self):
        """廉价初审不能绕过强档 Agent 注入跨块一致性 claim。"""
        issues = [
            {
                "index": 0,
                "type": "terminology",
                "detail": "人名译法不符",
                "suggestion": "改用术语表译名",
                "consistency": {
                    "kind": "term",
                    "subject_source": "綾小路",
                    "proposed_value": "绫小路",
                },
                "unexpected": "drop me",
            }
        ]
        reviewer = Reviewer(
            FakeClient(handler=lambda m, t, j: _review_response(issues, 1)),
            _cfg(),
        )

        self.assertEqual(
            reviewer.review(["綾小路"], ["绫小路"]),
            [
                {
                    "index": 0,
                    "type": "terminology",
                    "detail": "人名译法不符",
                    "suggestion": "改用术语表译名",
                }
            ],
        )

    def test_reviewer_rejects_invalid_outer_schema(self):
        reviewer = Reviewer(
            FakeClient(handler=lambda m, t, j: json.dumps({"result": []})),
            _cfg(),
        )

        with self.assertRaisesRegex(ReviewOutputError, "completion_footer_not_last"):
            reviewer.review(["あ"], ["甲"])

    def test_reviewer_rejects_bare_issue_array_without_completion_footer(self):
        reviewer = Reviewer(
            FakeClient(
                handler=lambda m, t, j: json.dumps(
                    [
                        {
                            "index": 0,
                            "type": "missing",
                            "detail": "漏译",
                            "suggestion": "补译",
                        }
                    ],
                    ensure_ascii=False,
                )
            ),
            _cfg(),
        )

        with self.assertRaisesRegex(ReviewOutputError, "response_not_object"):
            reviewer.review(["あ"], ["甲"])

    def test_reviewer_rejects_wrong_completion_receipt(self):
        reviewer = Reviewer(
            FakeClient(handler=lambda m, t, j: _review_response([], 1)),
            _cfg(),
        )

        with self.assertRaisesRegex(ReviewOutputError, "reviewed_segments_mismatch"):
            reviewer.review(["あ", "い"], ["甲", "乙"])

    def test_repaired_output_must_still_pass_issue_schema(self):
        response = (
            '{"issues":[{"index":0,"type":"missing","detail":"漏译"}],'
            '"reviewed_segments":1,"complete":true'
        )
        reviewer = Reviewer(
            FakeClient(handler=lambda m, t, j: response),
            _cfg(),
        )

        with self.assertRaisesRegex(
            ReviewOutputError,
            "invalid_issue_suggestion",
        ):
            reviewer.review(["あ"], ["甲"])

    def test_valid_json_with_boolean_index_is_rejected(self):
        reviewer = Reviewer(
            FakeClient(
                handler=lambda m, t, j: _review_response(
                    [
                        {
                            "index": True,
                            "type": "missing",
                            "detail": "错误索引",
                            "suggestion": "补译",
                        }
                    ],
                    1,
                )
            ),
            _cfg(),
        )

        with self.assertRaisesRegex(ReviewOutputError, "invalid_issue_index"):
            reviewer.review(["あ"], ["甲"])

class TestPolisher(unittest.TestCase):
    def test_polish_ok(self):
        client = FakeClient(
            handler=lambda m, t, j: json.dumps(
                {"polished": [{"i": 0, "text": "润色甲"}, {"i": 1, "text": "润色乙"}]},
                ensure_ascii=False,
            )
        )
        p = Polisher(client, _cfg())
        out = p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(out, ["润色甲", "润色乙"])
        self.assertEqual(client.calls[-1]["tier"], "strong")

    def test_polish_mismatch_recovered_by_corrective_retry(self):
        # 索引缺漏（段合并/漂移的结构性痕迹）→ 整批纠偏重投自愈，不拆半。
        # 模拟首次缺索引 1 → 纠偏重投返回完整索引 → 等长、不抛异常。
        responses = [
            json.dumps({"polished": [{"i": 0, "text": "p0"}]}, ensure_ascii=False),
            json.dumps(
                {"polished": [{"i": 0, "text": "p0"}, {"i": 1, "text": "p1"}]},
                ensure_ascii=False,
            ),
        ]
        state = {"i": 0}

        def handler(messages, tier, json_mode):
            i = state["i"]
            state["i"] += 1
            return responses[i]

        p = Polisher(FakeClient(handler=handler), _cfg())
        out = p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(out, ["p0", "p1"])  # 纠偏重投后等长
        self.assertEqual(state["i"], 2)  # 一次初投 + 一次纠偏重投，未拆半

    def test_polish_single_segment_mismatch_raises(self):
        # 单段仍不符契约 → 真正模型失败，无法再拆，上抛（非静默回退）。
        client = FakeClient(
            handler=lambda m, t, j: json.dumps({"polished": []}, ensure_ascii=False)
        )
        p = Polisher(client, _cfg())
        with self.assertRaisesRegex(PolisherError, "polished_mismatch"):
            p.rewrite("polish", ["甲"])


class TestBackTranslator(unittest.TestCase):
    def test_check(self):
        def handler(messages, tier, json_mode):
            system = messages[0]["content"]
            if "回译译者" in system:
                return json.dumps({"backtranslations": ["あ", "い"]}, ensure_ascii=False)
            if "保真度" in system:
                return json.dumps(
                    {"issues": [{"index": 1, "detail": "含义改变"}]}, ensure_ascii=False
                )
            return "{}"

        bt = BackTranslator(FakeClient(handler=handler), _cfg())
        issues = bt.check(["あ", "い"], ["甲", "乙"])
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["index"], 1)


if __name__ == "__main__":
    unittest.main()
