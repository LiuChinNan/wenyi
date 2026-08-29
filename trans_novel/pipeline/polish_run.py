"""章节级 polish（mutation stage）运行记录。

polish 是唯一写回正文的阶段。每次运行前把整章 before 快照落盘（state/
gitignored，快照即唯一回滚源），成功后写 after 快照与 scope/content_digests
（subject=润色后该章摘要，context=润色后全书摘要）。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .runstore import StageRun, write_json_atomic


@dataclass(frozen=True)
class PolishOutcome:
    """一次已完成 polish 的正式结果及目录。"""

    run_dir: str
    result: dict[str, Any]
    usage: dict[str, Any]


class PolishRunStore(StageRun):
    """管理一次章节级 polish 的 before/after 快照、结果、事件与用量。

    目录：<book>/polishes/polish-<ts>/，含 before/chapter.json（覆写前整章，
    回滚源）、after/chapter.json（覆写后整章）、result.json、events.jsonl、
    usage.json。result.json 与 Review 同构：``scope``（求值范围）+
    ``content_digests``（subject=该章摘要 / context=全书摘要）。
    """

    usage_event_name = "polish_usage_recorded"

    def __init__(self, book_run_dir: str, *, now: datetime | None = None):
        super().__init__(book_run_dir, prefix="polish", root_name="polishes", now=now)
        self.polish_id = self.run_id
        self._chapter_index: int | None = None

    @property
    def before_path(self) -> str:
        """返回覆写前整章快照的绝对路径（回滚源）。"""
        return os.path.join(self.run_dir, "before", "chapter.json")

    @property
    def after_path(self) -> str:
        """返回覆写后整章快照的绝对路径。"""
        return os.path.join(self.run_dir, "after", "chapter.json")

    def write_before(self, chapter: dict[str, Any]) -> str:
        """原子保存覆写前整章快照并返回路径。"""
        write_json_atomic(self.before_path, chapter)
        return self.before_path

    def write_after(self, chapter: dict[str, Any]) -> str:
        """原子保存覆写后整章快照并返回路径。"""
        write_json_atomic(self.after_path, chapter)
        return self.after_path

    def start(self, *, chapter: int, before: dict[str, Any]) -> None:
        """在首次覆写前保存 before 快照并创建运行中结果。"""
        self._chapter_index = chapter
        self.write_before(before)
        self.write_result(
            {
                "polish_id": self.polish_id,
                "status": "running",
                "termination": "not_started",
                "scope": {"chapter": chapter},
                "content_digests": {"subject": "", "context": ""},
                "started_at": self.started_at,
                "summary": {"segment_count": 0},
            }
        )
        self.log_event("polish_started", polish_id=self.polish_id, chapter=chapter)

    def finish(
        self,
        *,
        status: str,
        termination: str,
        summary: dict[str, Any],
        subject_content_digest: str,
        context_content_digest: str,
        error: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """写入最终统一结果并返回其内存副本。"""
        result: dict[str, Any] = {
            "polish_id": self.polish_id,
            "status": status,
            "termination": termination,
            "scope": {"chapter": self._chapter_index},
            "content_digests": {
                "subject": subject_content_digest,
                "context": context_content_digest,
            },
            "started_at": self.started_at,
            "finished_at": datetime.now().astimezone().isoformat(timespec="microseconds"),
            "summary": dict(summary),
        }
        if error is not None:
            result["error"] = dict(error)
        self.write_result(result)
        self.log_event(
            "polish_finished",
            polish_id=self.polish_id,
            status=status,
            termination=termination,
            chapter=self._chapter_index,
        )
        return result


__all__ = ["PolishOutcome", "PolishRunStore"]
