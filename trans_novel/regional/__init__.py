"""regional：localization-tw 規範文件與參考詞庫的唯讀載入層。"""

from __future__ import annotations

from .loader import VENDOR_FILES, load_vendor_docs
from .manifest import DEFAULT_STAGE_FILES, compile_stage
from .store import RegionalTerm, rows_in, seed_from_vendor, seed_rows

__all__ = [
    "DEFAULT_STAGE_FILES",
    "RegionalTerm",
    "VENDOR_FILES",
    "compile_stage",
    "load_vendor_docs",
    "rows_in",
    "seed_from_vendor",
    "seed_rows",
]
