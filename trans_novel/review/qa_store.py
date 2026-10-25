"""全书一致性 QA 的运行记录（re-entry 闸的唯一状态来源）。

与 `polishes/`、`reviews/` 同构：目录 ``qa/qa-<stamp>/``，含 ``result.json``
（issues + 三指纹）、``usage.json``、``events.jsonl``。

re-entry 语义：章级输入摘要写在 ``Chapter.meta["qa_digest"]``（唯一 per-章 状态），
本目录只负责保存**检出结果**与**书级指纹**（系统提示摘要 / ledger / 术语表指纹）。
两者配合即可判定「同样的输入是否已经问过」：全部相符 → 0 请求直接复用 issues。
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any

from ..pipeline.runstore import StageRun

QA_ROOT = "qa"


class QaRunStore(StageRun):
    """管理一次全书一致性 QA 的运行目录与结果落盘。"""

    usage_event_name = "qa_usage_recorded"

    def __init__(self, book_run_dir: str, *, now: datetime | None = None):
        super().__init__(book_run_dir, prefix="qa", root_name=QA_ROOT, now=now)
        self.qa_id = self.run_id

    def finish(
        self,
        *,
        status: str,
        issues: list[Any],
        summary: dict[str, Any],
        chapter_digests: dict[int, str],
        system_digest: str,
        ledger: int | None,
        glossary_fingerprint: str,
        error: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """写入最终结果并返回其内存副本。"""
        result: dict[str, Any] = {
            "qa_id": self.qa_id,
            "status": status,
            "started_at": self.started_at,
            "finished_at": datetime.now().astimezone().isoformat(timespec="microseconds"),
            "chapter_digests": {str(ci): digest for ci, digest in chapter_digests.items()},
            "system_digest": system_digest,
            "ledger": ledger,
            "glossary_fingerprint": glossary_fingerprint,
            "summary": dict(summary),
            "issues": list(issues),
        }
        if error is not None:
            result["error"] = dict(error)
        self.write_result(result)
        self.log_event("qa_finished", status=status, issue_count=len(issues))
        return result


def latest_qa_result(book_run_dir: str) -> dict[str, Any] | None:
    """返回最近一次已完成的 QA 结果（无则 None）。新旧目录按名字排序。"""
    root = os.path.join(book_run_dir, QA_ROOT)
    try:
        names = sorted(entry for entry in os.listdir(root) if entry.startswith("qa-"))
    except OSError:
        return None
    for name in reversed(names):
        path = os.path.join(root, name, "result.json")
        try:
            with open(path, encoding="utf-8") as file:
                result = json.load(file)
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(result, dict) and result.get("status") == "completed":
            return result
    return None


__all__ = ["QA_ROOT", "QaRunStore", "latest_qa_result"]
