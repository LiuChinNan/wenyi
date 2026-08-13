"""HanLP 本地 NLP 標註（prepare --nlp 專用，可選功能）。

模型授權：HanLP 程式碼為 Apache-2.0（商用 OK）；zh/ja 預訓練模型為
CC BY-NC-SA 4.0（僅供研究/教學），商用請改用 jieba（MIT）等方案——
本模組不阻擋研究/教學使用，也不把模型授權寫入任何產物。

v12（2026-08-12）：本包另含 LLM 修正 POS/NER 標注閉環——
``ledger.py``（corrections.json 修正 SSOT，POS+NER 合一）、``refine.py``
（PosNerRefiner + apply_fixes + apply_pos_ner_overlay 消費端純函數）。
sidecar（nlp/ch{N}.nlp.json）是 **只讀 raw baseline**（HanLP runner 唯一
寫入者）；修正只寫 corrections.json；overlay 不落盤。
"""

from __future__ import annotations

from .digest import nlp_digest_for
from .errors import UnsupportedLanguageError
from .ledger import (
    LEDGER_SCHEMA_VERSION,
    empty_corrections,
    is_refined,
    list_low_confidence,
    load_corrections,
    mark_refined,
    normalize_occurrences,
    to_dict_tags_projection,
    upsert_entry,
    write_corrections,
)
from .refine import (
    PosNerRefiner,
    RefineOutputError,
    annotate_text_indices,
    apply_fixes,
    apply_pos_ner_overlay,
)
from .runner import HanLPRunner, analyzer_id_for

__all__ = [
    "HanLPRunner",
    "LEDGER_SCHEMA_VERSION",
    "PosNerRefiner",
    "RefineOutputError",
    "UnsupportedLanguageError",
    "analyzer_id_for",
    "annotate_text_indices",
    "apply_fixes",
    "apply_pos_ner_overlay",
    "empty_corrections",
    "is_refined",
    "list_low_confidence",
    "load_corrections",
    "mark_refined",
    "nlp_digest_for",
    "normalize_occurrences",
    "to_dict_tags_projection",
    "upsert_entry",
    "write_corrections",
]
