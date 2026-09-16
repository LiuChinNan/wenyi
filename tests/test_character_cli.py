"""character CLI 子命令测试：list / edit（analysis.json 角色身份 SSOT）。

task 09-16-analysis-json-ssot：角色身份以 analysis.json 为唯一权威来源；
character list/edit 走 character_identity 纯函数，不碰 canonical.json。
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


def test_character_list_shows_masters_aliases_manual_pragmatics(char_env: dict) -> None:
    """character list 列出 master / aliases / manual / pragmatics 可用性。"""
    runner = CliRunner()
    res = runner.invoke(
        app,
        [
            "--config",
            char_env["config_path"],
            "character",
            "list",
            char_env["src"],
        ],
    )
    assert res.exit_code == 0, res.output
    out = res.output
    assert "大海渡幸代" in out
    assert "大海渡" in out  # alias 列出
    assert "绫小路" in out
    # manual 标记：大海渡幸代 manual=True → 有 ✓
    assert "✓" in out


def test_character_edit_reparents_alias(char_env: dict) -> None:
    """character edit 把 alias 改挂到 master，更新 analysis.json（不碰 canonical.json）。"""
    runner = CliRunner()
    res = runner.invoke(
        app,
        [
            "--config",
            char_env["config_path"],
            "character",
            "edit",
            char_env["src"],
            "大海渡",
            "--master",
            "大海渡幸代",
            "--alias",
            "幸代",
        ],
    )
    assert res.exit_code == 0, res.output
    with open(os.path.join(char_env["run_dir"], "analysis.json"), encoding="utf-8") as f:
        data = json.load(f)
    index = {c["source"]: c for c in data["characters"]}
    # 大海渡 改挂到大海渡幸代（已是其 alias，幂等）
    assert "大海渡" in (index["大海渡幸代"].get("aliases") or [])
    # 不碰 canonical.json（不存在或无 characters 变化）
    canon_path = os.path.join(char_env["run_dir"], "canonical.json")
    if os.path.isfile(canon_path):
        with open(canon_path, encoding="utf-8") as f:
            canon = json.load(f)
        assert "characters" not in canon or not canon.get("characters")


class TestCharacterMergeRebuild:
    """character merge / rebuild：reduce 開關 + legacy canonical 投影（派生非權威）。"""

    def _invoke(self, char_env: dict, args: list[str], monkeypatch) -> object:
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

    def test_merge_chapters_csv_passthrough(self, char_env: dict, monkeypatch) -> None:
        res, calls = self._invoke(
            char_env, ["character", "merge", char_env["src"], "--chapters", "2,3"], monkeypatch
        )
        assert res.exit_code == 0, res.output
        assert calls["chapters"] == [2, 3]

    def test_rebuild_writes_legacy_canonical_projection(self, char_env: dict, monkeypatch) -> None:
        res, calls = self._invoke(char_env, ["character", "rebuild", char_env["src"]], monkeypatch)
        assert res.exit_code == 0, res.output
        with open(os.path.join(char_env["run_dir"], "canonical.json"), encoding="utf-8") as f:
            canon = json.load(f)
        # 派生投影：source 為 key、aliases 去 self、manual 複製
        assert canon["characters"]["大海渡幸代"]["aliases"] == ["大海渡女史"]
        assert canon["characters"]["大海渡幸代"]["manual"] is True
        # 不污染術語（term canonical 行為不變）
        assert canon.get("terms", {}) == {}
