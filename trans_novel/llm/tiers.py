"""模型档位解析。"""

from __future__ import annotations

from typing import TypeVar

TierConfigT = TypeVar("TierConfigT")

# 缺档回退链：向“更便宜优先”回退，绝不因缺档反而升到更贵的档
_TIER_FALLBACK = {"fast": ("cheap", "strong"), "cheap": ("strong",), "strong": ()}

# 档位贵→贱顺序：判断类任务用上一档，机械执行类任务降一档
_TIER_ORDER = ("strong", "cheap", "fast")


def resolve_tier(tiers: dict[str, TierConfigT], tier: str) -> TierConfigT:
    """按回退链解析 tier 配置。缺 strong 时 KeyError（与旧行为一致）。"""
    if tier in tiers:
        return tiers[tier]
    for fallback in _TIER_FALLBACK.get(tier, ("strong",)):
        if fallback in tiers:
            return tiers[fallback]
    return tiers["strong"]


def next_tier_below(tier: str) -> str:
    """返回比 tier 低一档（更便宜）的档位名；已是最低档 fast 时原样返回。"""
    index = _TIER_ORDER.index(tier) if tier in _TIER_ORDER else 0
    return _TIER_ORDER[min(index + 1, len(_TIER_ORDER) - 1)]
