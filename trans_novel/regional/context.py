"""Runtime 用的 regional 快照：一次載入文件，依 stage 分發。

本模組不讀 config 檔案、不建立 agent；它只把 ``Config.regional`` 解析成
不可變快照，供 PipelineRuntime 掛到 agent。預設關閉時所有查詢回空，
既有 pipeline byte 不變。
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from typing import Any

from .loader import default_vendor_path, load_vendor_docs
from .manifest import compile_stage
from .store import RegionalTerm, rows_in

_LOGGER = logging.getLogger(__name__)

_TW_TARGETS = {"zh_tw", "zh_hant", "zh_hant_tw", "tw", "zht", "繁體", "繁体"}
_ZH_SOURCES = {"zh", "zh_cn", "zh_sg", "zh_hans", "zh_hans_cn", "chinese", "中文", "汉语", "漢語"}
_JA_SOURCES = {"ja", "jp", "jpn", "japanese", "日文", "日语", "日語"}


def _norm(code: str) -> str:
    return (code or "").strip().lower().replace("-", "_")


def _canon_tw_target(code: str) -> str:
    """把 zh_TW / zh-Hant / zh_Hant_TW 等別名收斂成 zh_tw。"""
    normalized = _norm(code)
    if normalized in _TW_TARGETS or normalized.startswith("zh_tw"):
        return "zh_tw"
    return normalized


def _is_tw_target(code: str) -> bool:
    normalized = _norm(code)
    return normalized in _TW_TARGETS or normalized.startswith("zh_tw")


def _source_pair_source(code: str) -> str:
    normalized = _norm(code)
    if normalized in _JA_SOURCES:
        return "ja"
    if normalized in _ZH_SOURCES:
        return "zh"
    return normalized[:2] if normalized[:2].isalpha() else ""


def _pair_for(src: str, tgt: str) -> str:
    """把 agent 的 src/tgt 映射成 DB 的 pair 鍵；非支援 pair 回空串。"""
    if not _is_tw_target(tgt):
        return ""
    source = _source_pair_source(src)
    if source in {"zh", "ja"}:
        return f"{source}->zh_TW"
    return ""


@dataclass(frozen=True)
class RegionalContext:
    """一次 runtime 的 regional 快照。"""

    enabled: bool = False
    blocks: dict[str, str] = field(default_factory=dict)
    db_path: str = ""
    max_rows: int = 20

    @classmethod
    def from_config(cls, config: Any) -> "RegionalContext":
        """由 Config 建快照；任何載入錯誤都降級為空，不中斷 pipeline。"""
        settings = getattr(config, "regional", None)
        if settings is None or not settings.enabled:
            return cls()
        target = getattr(config, "target_lang", "")
        if not _is_tw_target(target):
            return cls()
        allowed_targets = {_canon_tw_target(code) for code in settings.target_langs}
        if _canon_tw_target(target) not in allowed_targets:
            return cls()

        stage_files = settings.stage_files
        if not stage_files:
            return cls(
                enabled=True,
                blocks={},
                db_path=settings.db_path,
                max_rows=settings.max_rows_per_batch,
            )
        vendor = settings.vendor_path or os.environ.get("LOCALIZATION_TW_PATH")
        vendor_path = vendor or str(default_vendor_path())
        docs = load_vendor_docs(vendor_path)
        blocks: dict[str, str] = {}
        try:
            for stage in stage_files:
                blocks[stage] = compile_stage(
                    stage,
                    docs,
                    stage_files,
                    src=getattr(config, "source_lang", ""),
                )
        except (OSError, ValueError) as error:
            _LOGGER.warning("regional stage 編譯失敗，降級為空：%s", error)
            blocks = {}
        return cls(
            enabled=True,
            blocks=blocks,
            db_path=settings.db_path,
            max_rows=settings.max_rows_per_batch,
        )

    def block(self, stage: str) -> str:
        """取某 stage 的參考區塊；未設定回空串。"""
        return self.blocks.get(stage, "")

    def rows_for(self, src: str, tgt: str, text: str) -> list[RegionalTerm]:
        """取當前 pair 命中 rows；DB 缺失或 pair 不支援時回空。"""
        if not self.enabled or not self.db_path or self.max_rows <= 0:
            return []
        pair = _pair_for(src, tgt)
        if not pair:
            return []
        return rows_in(self.db_path, pair, text, self.max_rows)
