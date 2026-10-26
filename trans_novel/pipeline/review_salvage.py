"""Review 残料抢救（salvage）：把中断 Review 的 issues 升格成可套用 changes。

背景（真實案例，2026-10-26）：``review`` 是只读影子阶段，``ReviewRunStore``
只在 ``finish`` 时把 ``changes[]`` 写进 ``result.json``；而 ``changes`` 本身由
fix 阶段对 overlay 的 patch 产生。于是：

- ``status=running``（进程被杀）／``status=failed``（LLM 502）的 Review 记录
  ``changes`` **恒为 0**——即使它已经跑完前十几个 chunk 的审校；
- 那些 chunk 的 issues 带着**完整段落改写文本**（``suggestion``），却只能烂在
  ``reviews/<id>/chunks/*.json`` 里。

本模块把这些残料解析成与 ``changes[]`` 同形状的行（``review_result="salvaged"``），
交给 ``ReviewApplyService`` 走**同一套逐段三态闸**落盘。零 LLM、零写入、纯读。

判定优先级（见 design.md §2）：

1. ``rounds/final/initial_issues.json``——崩溃时已聚合的仲裁后结果（品质最高）；
2. ``chunks/*.json`` 的 ``initial_issues`` ∪ ``issues``（覆盖 running 记录）；
3. 剔除集：``rounds/final/dismissed_issues.json`` ∪ 各 chunk 的 ``dismissed``
   —— 仲裁驳回的候选**不得复活**。
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

#: 抢救行在 ``applied[]`` 里的来源标记（可追溯：不是 fix 阶段的 patch）。
SALVAGED_RESULT = "salvaged"

#: 查詢當前正式譯文：``(chapter, index) -> target``（缺章/越界回 ``None``）。
CurrentLookup = Callable[[int, int], "str | None"]

#: 差量式建議的分隔符（``A → B`` / ``A -> B``）。
_ARROW = re.compile(r"\s*(?:→|->|—>)\s*")

#: 改寫指令標記：出現即視為「不是整段譯文」。
_INSTRUCTION_MARKERS = (
    "改為",
    "改为",
    "將「",
    "将「",
    "見上條",
    "见上条",
    "合併修改",
    "合并修改",
    "（見",
    "(见",
)

#: 整段譯文的長度比容忍帶（相對當前譯文）。
_MIN_LEN_RATIO = 0.4
_MAX_LEN_RATIO = 2.5


def resolve_suggestion(suggestion: str, current: str | None) -> str | None:
    """把一條 ``suggestion`` 解析成**可直接寫入的整段譯文**；不可信則回 ``None``。

    真書實測（2026-10-26）三種類形，必須分開處理：

    1. **整段改寫**（多數）：直接可用。
    2. **差量式** ``舊片段 → 新片段``：只把該片段在當前譯文中替換（要求左側在
       當前譯文**恰好出現一次**，否則無法安全定位 → 放棄）。
    3. **改寫指令** ``改為「X」``／``將「A」改為「B」``／``（見上条合并修改）``：
       不是整段文本 → 放棄（用 LLM 猜等於二次臆造）。

    另有**片段守門**：長度落在當前譯文 0.4–2.5 倍之外者視為 snippet/雜訊 →
    放棄。當前譯文未知（``current is None``）時不做長度判定，但差量式一律放棄。
    """
    text = suggestion.strip()
    if not text:
        return None
    parts = _ARROW.split(text)
    if len(parts) >= 2:
        left, right = parts[0].strip(), parts[-1].strip()
        if not left or not right or not current:
            return None
        if current.count(left) != 1:
            return None
        return current.replace(left, right, 1)
    if any(marker in text for marker in _INSTRUCTION_MARKERS):
        return None
    if current:
        if not (_MIN_LEN_RATIO * len(current) <= len(text) <= _MAX_LEN_RATIO * len(current)):
            return None
    return text


@dataclass
class SalvageCatalog:
    """一次抢救解析的结果（空 catalog = 无可抢救残料）。"""

    changes: list[dict[str, Any]] = field(default_factory=list)
    conflicts: int = 0
    invalid: int = 0
    #: 建議是「改寫指令」（``A → B`` 無法安全解析、``改為「…」``、片段級 snippet）
    #: 而非整段譯文 → 一律跳過。真書 2026-10-26 事故：指令被當譯文寫進正文，
    #: 33 段中 17 段污染，靠 before 快照全數回滾。
    instructional: int = 0
    source: str = ""

    @property
    def count(self) -> int:
        """可抢救的行数（菜單／錯誤訊息用）。"""
        return len(self.changes)


def salvageable_count(
    run_dir: str,
    review_id: str,
    started_at: str,
    *,
    current_of: CurrentLookup | None = None,
) -> int:
    """只取数量（菜單顯示用）：內部仍走完整解析，保證與實際可套數一致。"""
    return load_catalog(run_dir, review_id, started_at, current_of=current_of).count


def load_catalog(
    run_dir: str,
    review_id: str,
    started_at: str,
    *,
    current_of: CurrentLookup | None = None,
) -> SalvageCatalog:
    """解析指定 Review 的残料并转成 change 行（fail-soft，缺檔即空 catalog）。

    ``current_of(chapter, index)`` 提供**当前正式译文**（服务侧已载入章节），
    用于 ① 差量式建議的安全替換 ② 片段級建議的長度守門；缺它時差量式一律放棄
    （見 ``resolve_suggestion``）。
    """
    review_dir = os.path.join(run_dir, "reviews", review_id)
    chunks = _read_chunk_docs(review_dir)
    dismissed_ids, dismissed_keys = _dismissed(review_dir, chunks)
    issues, source = _collect_issues(review_dir, chunks)
    catalog = SalvageCatalog(source=source)
    picked: dict[tuple[int, int], dict[str, Any]] = {}
    rounds: dict[tuple[int, int], int] = {}
    for issue in issues:
        if not isinstance(issue, dict):
            catalog.invalid += 1
            continue
        if _is_dismissed(issue, dismissed_ids, dismissed_keys):
            continue
        chapter = issue.get("chapter")
        index = issue.get("index")
        suggestion = issue.get("suggestion")
        if not _is_int(chapter) or not _is_int(index):
            catalog.invalid += 1
            continue
        if not isinstance(suggestion, str) or not suggestion.strip():
            catalog.invalid += 1
            continue
        suggestion = suggestion.strip()
        current = current_of(int(chapter), int(index)) if current_of is not None else None
        resolved = resolve_suggestion(suggestion, current)
        if resolved is None:
            catalog.instructional += 1
            continue
        suggestion = resolved
        key = (int(chapter), int(index))
        row = {
            "chapter": int(chapter),
            "index": int(index),
            # 旧格式路径：无 base_target → _SnapshotChain 以本源的 started_at 回推。
            "base_target": None,
            "suggested_target": suggestion,
            "review_result": SALVAGED_RESULT,
            "issue_keys": _issue_keys(issue, key),
            "review_started_at": started_at,
            "salvage_issue": _issue_payload(issue),
        }
        existing = picked.get(key)
        review_round = _round_of(issue)
        if existing is None:
            picked[key] = row
            rounds[key] = review_round
            continue
        if existing["suggested_target"] != suggestion:
            # 同段不同建议：只留 review_round 较大者（同轮取后出现者）。
            catalog.conflicts += 1
            if review_round < rounds.get(key, 0):
                continue
        picked[key] = row
        rounds[key] = review_round
    catalog.changes = [picked[key] for key in sorted(picked)]
    return catalog


# ── 内部：讀檔 ──────────────────────────────────────────────────────────
def _read_json(path: str) -> Any:
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError):
        return None


def _read_list(path: str) -> list[Any]:
    data = _read_json(path)
    return data if isinstance(data, list) else []


#: chunk 檔名格式：``r<輪>-ch<章>-base<chunk 起始位置>-n<段數>.json``。
_CHUNK_NAME = re.compile(r"r(?P<round>\d+)-ch(?P<chapter>\d+)-base(?P<base>\d+)-n(?P<count>\d+)")


@dataclass
class _ChunkDoc:
    """一個 chunk 檔：內容 + 由檔名推出的章與 chunk 起點。"""

    name: str
    data: dict[str, Any]
    chapter: int | None
    base: int


def _read_chunk_docs(review_dir: str) -> list[_ChunkDoc]:
    """讀 ``chunks/*.json``（缺目錄／壞檔安靜跳過），並解析檔名中的章／起點。"""
    chunk_dir = os.path.join(review_dir, "chunks")
    try:
        names = sorted(os.listdir(chunk_dir))
    except OSError:
        return []
    docs: list[_ChunkDoc] = []
    for name in names:
        if not name.endswith(".json"):
            continue
        data = _read_json(os.path.join(chunk_dir, name))
        if not isinstance(data, dict):
            continue
        match = _CHUNK_NAME.search(name)
        docs.append(
            _ChunkDoc(
                name=name,
                data=data,
                chapter=int(match.group("chapter")) if match else None,
                base=int(match.group("base")) if match else 0,
            )
        )
    return docs


def _collect_issues(
    review_dir: str,
    chunks: list[_ChunkDoc],
) -> tuple[list[dict[str, Any]], str]:
    """取 issue 清單：優先 rounds/final 聚合結果，否則逐 chunk 原始（去重）。

    **索引語義（真書實測，2026-10-26）**：chunk 檔內 ``issues``（後處理後，帶
    ``candidate_id``）已是**全章絕對位置**；``initial_issues``（模型原吐）是
    **chunk 內相對位置**——需加檔名 ``base<起始位置>``。故優先 ``issues``，
    缺才退回 ``initial_issues`` 並補 base（同章只取先有資料者，避免兩種座標混用）。
    """
    final = _read_list(os.path.join(review_dir, "rounds", "final", "initial_issues.json"))
    if final:
        return [item for item in final if isinstance(item, dict)], "rounds_final"
    issues: list[dict[str, Any]] = []
    seen: set[tuple[Any, Any, Any, Any]] = set()
    for chunk in chunks:
        processed = chunk.data.get("issues")
        raw = chunk.data.get("initial_issues")
        entries: list[Any]
        relative = False
        if isinstance(processed, list) and processed:
            entries = processed
        elif isinstance(raw, list):
            entries = raw
            relative = True
        else:
            continue
        for issue in entries:
            if not isinstance(issue, dict):
                continue
            normalized = dict(issue)
            if "chapter" not in normalized and chunk.chapter is not None:
                normalized["chapter"] = chunk.chapter
            if relative and _is_int(normalized.get("index")):
                # 相對位置 → 全章位置（與 changes[].index 同口徑）。
                normalized["index"] = int(normalized["index"]) + chunk.base
            # 去重键含 suggestion：同位置不同建议要留到冲突判定（R3），
            # 不能在这里被当成同一條丢掉。
            key = (
                normalized.get("chapter"),
                normalized.get("index"),
                normalized.get("detail"),
                normalized.get("suggestion"),
            )
            if key in seen:
                continue
            seen.add(key)
            issues.append(normalized)
    return issues, ("chunks" if issues else "")


def _dismissed(
    review_dir: str,
    chunks: list[_ChunkDoc],
) -> tuple[set[str], set[tuple[int, int, str]]]:
    """仲裁駁回集：檔案層權威 + 各 chunk 補（真書 chunks 內 dismissed 恆為空）。"""
    ids: set[str] = set()
    keys: set[tuple[int, int, str]] = set()

    def _add(issue: Any) -> None:
        if not isinstance(issue, dict):
            return
        candidate_id = issue.get("candidate_id")
        if isinstance(candidate_id, str) and candidate_id:
            ids.add(candidate_id)
        chapter, index = issue.get("chapter"), issue.get("index")
        if _is_int(chapter) and _is_int(index):
            keys.add((int(chapter), int(index), str(issue.get("detail") or "")))

    for issue in _read_list(os.path.join(review_dir, "rounds", "final", "dismissed_issues.json")):
        _add(issue)
    for chunk in chunks:
        entries = chunk.data.get("dismissed")
        if isinstance(entries, list):
            for issue in entries:
                _add(issue)
    return ids, keys


# ── 内部：欄位守門 ──────────────────────────────────────────────────────
def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _round_of(issue: dict[str, Any]) -> int:
    value = issue.get("review_round")
    return int(value) if _is_int(value) else 0


def _is_dismissed(
    issue: dict[str, Any],
    dismissed_ids: set[str],
    dismissed_keys: set[tuple[int, int, str]],
) -> bool:
    candidate_id = issue.get("candidate_id")
    if isinstance(candidate_id, str) and candidate_id in dismissed_ids:
        return True
    chapter, index = issue.get("chapter"), issue.get("index")
    if _is_int(chapter) and _is_int(index):
        return (int(chapter), int(index), str(issue.get("detail") or "")) in dismissed_keys
    return False


def _issue_keys(issue: dict[str, Any], key: tuple[int, int]) -> list[str]:
    """理由池鍵：優先用 ``candidate_id``（跨檔可比），否則造一個穩定合成鍵。"""
    candidate_id = issue.get("candidate_id")
    if isinstance(candidate_id, str) and candidate_id:
        return [candidate_id]
    return [f"salvage:ch{key[0]}:{key[1]}"]


def _issue_payload(issue: dict[str, Any]) -> dict[str, str]:
    """理由行所需的四要素（type/detail/suggestion），非字串一律空字串。"""
    return {
        "type": str(issue.get("type") or "issue"),
        "detail": str(issue.get("detail") or ""),
        "suggestion": str(issue.get("suggestion") or ""),
    }
