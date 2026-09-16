"""character CLI 子命令测试：merge（analysis.json 角色身份 SSOT）。

task 09-16-character-commands-trim：character 命令只保留 merge；list / edit /
rebuild 已移除。merge 是既有 reduce 的薄別名（extract/dialog 關、reduce 開）。
角色 SSOT = analysis.json；術語 SSOT = glossary.db；canonical.json 僅為 merge 日誌。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

import trans_novel.cli as cli
from trans_novel.cli import app


def _write_config(state_dir: str, path: str) -> None:
    """写临时 config.yaml（provider=fake，state_dir 指向临时目录）。"""
    raw = {
        "language": {"source": "ja", "target": "zh-TW"},
        "llm": {
            "provider": "fake",
            "tiers": {"strong": {"model": "p"}, "cheap": {"model": "f"}},
        },
        "paths": {"state_dir": state_dir},
    }
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(raw, f)


@pytest.fixture()
def char_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """临时 state 目录 + 临时 config + 源文件 + manifest/analysis。"""
    state_dir = str(tmp_path / "state")
    os.makedirs(state_dir, exist_ok=True)
    config_path = str(tmp_path / "config.yaml")
    _write_config(state_dir, config_path)
    monkeypatch.setitem(cli._CONFIG, "path", config_path)
    monkeypatch.setitem(cli._CONFIG, "skip_api_check", False)

    # 源文件（.txt，load_document 可解析）
    src = tmp_path / "book.txt"
    src.write_text("大海渡在教室。\n大海渡幸代教授到了。\n", encoding="utf-8")

    # run_dir = state_dir/book（slugify(doc.title)，doc.title 来自文件名 'book'）
    run_dir = os.path.join(state_dir, "book")
    os.makedirs(run_dir, exist_ok=True)
    with open(os.path.join(run_dir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(
            {"chapters": [{"index": 0}], "source_lang": "ja", "target_lang": "zh-TW"},
            f,
        )
    with open(os.path.join(run_dir, "analysis.json"), "w", encoding="utf-8") as f:
        json.dump(
            {
                "characters": [
                    {
                        "source": "大海渡幸代",
                        "aliases": ["大海渡", "幸代"],
                        "manual": True,
                        "gender": "女",
                        "pragmatics": {"tenor": "亲密"},
                    },
                    {"source": "绫小路", "aliases": [], "manual": False},
                ]
            },
            f,
            ensure_ascii=False,
        )
    return {
        "src": str(src),
        "run_dir": run_dir,
        "state_dir": state_dir,
        "config_path": config_path,
    }


class TestCharacterMerge:
    """character merge：reduce 開關 + canonical.json["characters"] 鍵結構不變。"""

    def _invoke(self, char_env: dict, args: list[str], monkeypatch) -> tuple[object, dict]:
        from trans_novel.pipeline import orchestrator as orch_mod
        from trans_novel.pipeline.runstore import RunStore

        calls: dict = {}

        def fake_run_understanding(self, input_path, chapters=None, progress=None,
                                   extract=True, dialog=True, reduce=True):
            calls.update(
                {"chapters": chapters, "extract": extract, "dialog": dialog, "reduce": reduce}
            )
            store = RunStore(char_env["run_dir"])
            # 模擬 reduce 後 analysis.json 有角色
            store.save_analysis(
                {"characters": [{"source": "大海渡幸代", "aliases": ["大海渡女史"], "manual": True}]},
            )
            return store

        monkeypatch.setattr(orch_mod.Orchestrator, "run_understanding", fake_run_understanding)
        runner = CliRunner()
        res = runner.invoke(app, ["--config", char_env["config_path"], *args])
        return res, calls

    def test_merge_runs_reduce_only(self, char_env: dict, monkeypatch) -> None:
        res, calls = self._invoke(char_env, ["character", "merge", char_env["src"]], monkeypatch)
        assert res.exit_code == 0, res.output
        assert calls["extract"] is False and calls["dialog"] is False and calls["reduce"] is True
        assert calls["chapters"] is None
        assert "角色归并完成" in res.output

    def test_merge_leaves_canonical_characters_untouched(
        self, char_env: dict, monkeypatch
    ) -> None:
        """merge 不讀寫 canonical.json["characters"]（角色 SSOT 在 analysis.json）。"""
        # 預置 canonical.json 的 characters 鍵（merge 日誌），merge 後該鍵結構不變。
        canon_path = os.path.join(char_env["run_dir"], "canonical.json")
        canon = {
            "version": 1,
            "characters": {
                "大海渡幸代": {"aliases": ["大海渡", "幸代"], "manual": True},
            },
            "terms": {},
            "conflicts": [],
        }
        with open(canon_path, "w", encoding="utf-8") as f:
            json.dump(canon, f, ensure_ascii=False)
        before = json.dumps(canon["characters"], sort_keys=True)

        res, calls = self._invoke(char_env, ["character", "merge", char_env["src"]], monkeypatch)
        assert res.exit_code == 0, res.output
        with open(canon_path, encoding="utf-8") as f:
            after = json.load(f)
        assert json.dumps(after.get("characters"), sort_keys=True) == before
