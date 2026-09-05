"""角色語用 QA 計數（issue 06）：確定性 ``pragmatics_mismatch`` 計數，純函數、零 LLM。

口徑對標 `PRAGMATICS_RULE`，只做機器可判的語域/口語度檢查：
- ``register`` 含「口語/輕鬆/短句」→ 譯文若含書面/文言腔 → 1 次違規。
- ``target_voice`` 含具體禁用詞 → 譯文若含禁用詞 → 1 次違規。
- 僅 ``status`` 為 ``auto`` / ``confirmed`` 的已歸屬段參與計數；
  ``unresolved`` / ``mixed`` / 無說話人 / 說話人無 pragmatics 檔案 → 豁免（0）。
- 缺 pragmatics / 缺歸屬 → 計數 0，行為等同今日（向後相容）。

告警不阻斷：呼叫方（``ReviewService.run_consistency_qa``）只記事件
``pragmatics_qa_finished``，不抛錯、不改 exit code。
"""

from __future__ import annotations

import re
from typing import Any

# 書面腔標記（與 PRAGMATICS_RULE 同源：register 口語時禁書面/文言/敬語）。
_FORMAL_MARKERS = ("文言", "書面", "莊重", "詩意", "凝脂", "瀲灩", "您", "請")

# 口語度標記（register 含這些詞時，譯文不得含書面腔）。
_COLLOQUIAL_MARKERS = ("口語", "輕鬆", "短句", "吐槽", "喜劇", "日常", "幽默")

_RESOLVED_STATUSES = frozenset({"auto", "confirmed"})

__all__ = ["count_pragmatics_mismatch"]


def _pragmatics_of(characters: list[dict] | None, speaker: str | None) -> dict:
    """按說話人名找角色語用檔案；找不到回空 dict（豁免）。"""
    if not speaker:
        return {}
    for c in characters or []:
        if not isinstance(c, dict):
            continue
        if c.get("source") == speaker or c.get("target") == speaker:
            prag = c.get("pragmatics")
            return prag if isinstance(prag, dict) else {}
    return {}


def count_pragmatics_mismatch(
    targets: list[str],
    speakers: list[str | None] | None,
    statuses: list[str | None] | None,
    characters: list[dict] | None,
) -> tuple[int, list]:
    """回傳 (pragmatics_mismatch 計數, 明細列表)。

    targets / speakers / statuses 等長對齊（段級）；長度不一時
    按最短截斷，不抛錯（QA 永不阻斷）。
    """
    targets = targets or []
    speakers = speakers or []
    statuses = statuses or []
    n = min(len(targets), len(speakers), len(statuses)) if targets else 0
    count = 0
    details: list[dict[str, Any]] = []
    for i in range(n):
        status = statuses[i]
        if status not in _RESOLVED_STATUSES:
            continue
        speaker = speakers[i]
        prag = _pragmatics_of(characters, speaker)
        if not prag:
            continue
        register = prag.get("register")
        target_voice = prag.get("target_voice")
        text = targets[i] or ""
        # register 含口語標記 → 譯文不得含書面腔
        if isinstance(register, str) and any(m in register for m in _COLLOQUIAL_MARKERS):
            if any(m in text for m in _FORMAL_MARKERS):
                count += 1
                details.append(
                    {
                        "index": i,
                        "speaker": speaker,
                        "reason": "colloquial_register_with_formal_text",
                    }
                )
        # target_voice 含「禁」字樣的禁用詞 → 譯文若含該詞
        if isinstance(target_voice, str) and "禁" in target_voice:
            # 提取禁用詞（「不用X」/「禁X」模式，X 可含「」引號包裹）
            cleaned = target_voice.replace("「", "").replace("」", "")
            forbidden = re.findall(r"(?:不用|禁)([\u4e00-\u9fff/]+)", cleaned)
            for word in forbidden:
                # 禁用詞可能含「/」分隔（如「您/請」），逐詞檢查
                for w in word.split("/"):
                    if w and w in text:
                        count += 1
                        details.append(
                            {"index": i, "speaker": speaker, "reason": f"forbidden_word:{w}"}
                        )
                        break
                else:
                    continue
                break
    return count, details
