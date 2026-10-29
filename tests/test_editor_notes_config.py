"""編者註記層 config 總閘／分閘測試（fail-loud 校驗）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from trans_novel.config import Config


def _cfg(**language) -> Config:
    """用 language 段构造配置（其余字段走默认值）。"""
    return Config.from_dict({"language": language})


class TestEditorNotesDefaults(unittest.TestCase):
    def test_default_is_off_with_empty_kinds(self):
        cfg = Config.from_dict({})

        self.assertFalse(cfg.editor_notes)
        self.assertEqual(cfg.editor_presets, {})
        self.assertEqual(cfg.enabled_editor_note_kinds(), frozenset())

    def test_master_on_without_presets_yields_empty_set(self):
        cfg = _cfg(editor_notes=True)

        self.assertTrue(cfg.editor_notes)
        self.assertEqual(cfg.enabled_editor_note_kinds(), frozenset())

    def test_master_on_with_all_presets_yields_kind_union(self):
        cfg = _cfg(
            editor_notes=True,
            editor_presets={
                "preset_translator_master": True,
                "preset_R18_female_master": True,
            },
        )

        self.assertEqual(
            cfg.enabled_editor_note_kinds(), frozenset({"lang_teaching", "r18_supplement"})
        )

    def test_partial_presets_yield_partial_kinds(self):
        cfg = _cfg(
            editor_notes=True,
            editor_presets={
                "preset_translator_master": True,
                "preset_R18_female_master": False,
            },
        )

        self.assertEqual(cfg.enabled_editor_note_kinds(), frozenset({"lang_teaching"}))

    def test_master_off_overrides_enabled_presets(self):
        cfg = _cfg(
            editor_notes=False,
            editor_presets={"preset_translator_master": True},
        )

        self.assertTrue(cfg.editor_presets["preset_translator_master"])
        self.assertEqual(cfg.enabled_editor_note_kinds(), frozenset())


class TestEditorNotesValidation(unittest.TestCase):
    def test_unregistered_preset_key_raises(self):
        with self.assertRaises(ValueError) as ctx:
            _cfg(editor_notes=True, editor_presets={"preset_typo": True})

        self.assertIn("preset_typo", str(ctx.exception))

    def test_non_bool_preset_value_raises(self):
        with self.assertRaises(ValueError):
            _cfg(editor_notes=True, editor_presets={"preset_translator_master": "yes"})

    def test_non_bool_master_switch_raises(self):
        with self.assertRaises(ValueError):
            _cfg(editor_notes="yes")

    def test_non_mapping_presets_raises(self):
        with self.assertRaises(ValueError):
            _cfg(editor_notes=True, editor_presets=["preset_translator_master"])


class TestEditorNotesDefaultYaml(unittest.TestCase):
    def test_generated_yaml_contains_master_switch_and_presets(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "config.yaml"
            Config.create_default_file(str(path))
            generated = path.read_text(encoding="utf-8")

            self.assertIn("editor_notes: no", generated)
            self.assertIn("editor_presets:\n", generated)
            self.assertIn("    preset_translator_master: no", generated)
            self.assertIn("    preset_R18_female_master: no", generated)
            self.assertIn("    preset_R18_director_master: no", generated)

            cfg = Config.load(str(path))
            self.assertFalse(cfg.editor_notes)
            self.assertEqual(cfg.enabled_editor_note_kinds(), frozenset())


class TestEditorNotesConcurrency(unittest.TestCase):
    def test_concurrency_bounds(self):
        """並發數 1–8 合法；0 與 9 由 pydantic 邊界擋下（fail-loud）。"""
        self.assertEqual(
            Config.from_dict(
                {"pipeline": {"editor_notes_concurrency": 1}}
            ).pipeline.editor_notes_concurrency,
            1,
        )
        self.assertEqual(
            Config.from_dict(
                {"pipeline": {"editor_notes_concurrency": 8}}
            ).pipeline.editor_notes_concurrency,
            8,
        )
        for bad in (0, 9):
            with self.assertRaises(ValueError):
                Config.from_dict({"pipeline": {"editor_notes_concurrency": bad}})


if __name__ == "__main__":
    unittest.main()
