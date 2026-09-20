"""glossary refine 增強測試：alias group（analysis.json）+ ruby 上下文 + 書級 scope。"""

from __future__ import annotations

import os
import types
import unittest

from trans_novel.glossary.refiner import (
    Refiner,
    _book_scope_text,
    _character_group,
)
from trans_novel.glossary.store import GlossaryStore
from trans_novel.nlp.grep import build_ruby_context

BOOK = (
    "state/全人類が全裸で日常生活を送ることになった結果_"
    "女友達と３人でハーレム乱交三昧の日々が始まりました_All"
)


class _FakeClient:
    def __init__(self, captured: dict, source: str):
        self._captured = captured
        self._source = source

    def complete_json(self, messages, *, tier=None, max_tokens=None, stage=None, schema=None):
        self._captured["messages"] = messages
        return {
            "source": self._source,
            "target": "測試譯名",
            "reading": "",
            "aliases": [],
            "note": "",
            "rationale": "",
        }

    def complete(self, *args, **kwargs):
        return ""


class TestRefineAliasGroup(unittest.TestCase):
    def test_character_group(self):
        analysis = {
            "characters": [
                {"source": "柊木静音", "aliases": ["柊木", "柊木さん", "静音", "静音さん"]}
            ]
        }
        self.assertEqual(
            _character_group(analysis, "柊木さん"),
            ["柊木静音", "柊木", "柊木さん", "静音", "静音さん"],
        )
        self.assertIsNone(_character_group(analysis, "不存在"))

    def test_book_scope_text(self):
        a = {"content_rating": "R-18+", "genre": "青春校園性喜劇", "tone": "輕鬆調侃"}
        self.assertIn("R-18+", _book_scope_text(a))
        self.assertIn("【書級設定】", _book_scope_text(a))
        self.assertEqual(_book_scope_text({}), "")

    @unittest.skipUnless(os.path.isdir(BOOK), "requires book state dir")
    def test_build_ruby_context(self):
        out = build_ruby_context(BOOK, "梅屋敷櫻子")
        self.assertIn("〘", out)

    @unittest.skipUnless(os.path.isdir(BOOK), "requires book state dir")
    def test_research_prompt_has_blocks(self):
        # 梅屋敷櫻子 同時具備 alias group（analysis.json）與 ruby 段（ch11）
        captured: dict = {}
        client = _FakeClient(captured, "梅屋敷櫻子")
        cfg = types.SimpleNamespace(source_lang="ja", target_lang="zh")
        refiner = Refiner(client, cfg, run_dir=BOOK)  # type: ignore[arg-type]
        store = GlossaryStore(os.path.join(BOOK, "glossary.db"))
        try:
            sugg = refiner.research(
                "梅屋敷櫻子", "source: 梅屋敷櫻子\ntarget: 梅屋敷櫻子", store=store
            )
        finally:
            store.close()
        self.assertIsNotNone(sugg)
        sys_msg = captured["messages"][0]["content"]
        user_msg = captured["messages"][1]["content"]
        # alias group 塊來自 analysis.json
        self.assertIn("alias group", user_msg)
        self.assertIn("梅屋敷櫻子", user_msg)
        # 書級 scope（R-18+）來自 analysis.json
        self.assertIn("R-18+", user_msg)
        # ruby 讀音上下文（梅屋敷櫻子 在 ch11 含 〘〙）
        self.assertIn("〘", user_msg)
        # persona 未被改寫（仍含 $tgt_label 語用學）
        self.assertIn("語用學", sys_msg)
        # 繁體規則
        self.assertIn("台灣繁體中文", sys_msg)
        # 區分翻譯指令
        self.assertIn("區分翻譯", user_msg)


if __name__ == "__main__":
    unittest.main()
