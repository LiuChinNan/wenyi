"""digest/state 正規化（主產出與備援共用，單一形狀）。

契約（2026-10-29 `10-29-prompt-contract-p0`）：
- ``state`` 是「角色 → 狀態」物件；LLM 可能回 dict / list[{character,state}] / str。
  兩種 producer（analyzer 統掃、synopsis 備援）必須得到**同一個形狀**（先前備援缺 list
  分支 → 模型回 list 時備援靜默丟 state）。
- **不截斷**（`llm-output-preservation.md`：state 是描述性欄位，除 glossary SSOT 外不得
  因長度丟棄）。超過 prompt 上限（``DIGEST_STATE_MAX_CHARS``）只回報，由呼叫端發事件。
"""

from __future__ import annotations

from typing import Any

from . import prompts

__all__ = ["normalize_state"]


def normalize_state(raw: Any) -> tuple[dict[str, str], list[str]]:
    """回傳 ``(角色 → 狀態, 超長角色名單)``；不截斷、不丟內容。

    - dict：``{角色: 狀態}``
    - list：``[{"character"/"name": …, "state"/"text": …}]``
    - str：單一角色（鍵為空字串，由下游渲染時不加前綴）
    非上述形狀或空值 → ``({}, [])``。
    """
    cap = prompts.DIGEST_STATE_MAX_CHARS
    out: dict[str, str] = {}
    over_cap: list[str] = []

    def _put(name: str, value: str) -> None:
        value = value.strip()
        if not value:
            return
        key = name.strip()
        if key in out:
            # 同名衝突：留較長者（同鍵不可能並存；短版內容被長版覆蓋，非長度丟棄）
            if len(value) > len(out[key]):
                out[key] = value
        else:
            out[key] = value
        if len(out[key]) > cap and key not in over_cap:
            over_cap.append(key)

    if isinstance(raw, dict):
        for name, value in raw.items():
            if isinstance(name, str) and isinstance(value, str):
                _put(name, value)
    elif isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            name = item.get("character") or item.get("name") or ""
            value = item.get("state") or item.get("text") or ""
            if isinstance(name, str) and isinstance(value, str):
                _put(name, value)
    elif isinstance(raw, str):
        _put("", raw)
    return out, over_cap
