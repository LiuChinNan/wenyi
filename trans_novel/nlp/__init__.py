"""HanLP 本地 NLP 標註（prepare --nlp 專用，可選功能）。

模型授權：HanLP 程式碼為 Apache-2.0（商用 OK）；zh/ja 預訓練模型為
CC BY-NC-SA 4.0（僅供研究/教學），商用請改用 jieba（MIT）等方案——
本模組不阻擋研究/教學使用，也不把模型授權寫入任何產物。

v12（2026-08-12）：本包另含 LLM 修正 POS/NER 標注閉環——
``ledger.py``（corrections.json 修正 SSOT）、``refine.py``
（PosNerRefiner + apply_fixes + apply_pos_overlay 消費端純函數）。
sidecar（nlp/ch{N}.nlp.json）是 **只讀 raw baseline**（HanLP runner 唯一
寫入者）；修正只寫 corrections.json；overlay 不落盤。

REDESIGN（2026-08-13，T05）：corrections 結構改頂層 ``pos`` +
``ner_dict_tags`` 兩 key（無 ``kind`` / ``schema_version``）；NER 修正走
HanLP ``dict_tags`` 通道（T06 注入），POS 修正走 corrections overlay。
"""

from __future__ import annotations

from .annotations import render_source_annotations
from .digest import RENDER_VERSION, nlp_digest_for, nlp_digest_for_v2
from .errors import UnsupportedLanguageError
from .ledger import (
    MANUAL_DICT_FILE,
    NER_BLACKLIST_FILE,
    aggregate_lexical_evidence,
    empty_corrections,
    is_refined,
    list_low_confidence,
    load_corrections,
    load_manual_dicts,
    load_ner_blacklist,
    mark_refined,
    ner_blacklist_identity,
    ner_blacklist_identity_suffix,
    ner_dict_tags_for_hanlp,
    ner_entities_from_csv,
    normalize_occurrences,
    read_ner_candidates_csv,
    resolve_dict_state,
    resolve_ner_dict_state,
    reviewed_surfaces,
    reviewed_surfaces_from_csv,
    split_lexical_evidence,
    upsert_ner_dict_tag,
    upsert_pos,
    write_corrections,
    write_manual_dicts,
)
from .refine import (
    PosNerRefiner,
    RefineOutputError,
    annotate_text_indices,
    apply_fixes,
    apply_pos_overlay,
)
from .runner import HanLPRunner, analyzer_id_for
from .util import (
    anchor_exists,
    find_ranges,
    get_cached_translation,
    load_sidecar_seg,
    nlp_util_scan,
    pad_display,
    print_hit_segment,
    print_occurrences,
    ranges_to_tok_indices,
    render_occurrence,
    segment_search_text,
    tok_offsets,
)

__all__ = [
    "HanLPRunner",
    "MANUAL_DICT_FILE",
    "NER_BLACKLIST_FILE",
    "PosNerRefiner",
    "RefineOutputError",
    "UnsupportedLanguageError",
    "aggregate_lexical_evidence",
    "anchor_exists",
    "analyzer_id_for",
    "annotate_text_indices",
    "apply_fixes",
    "apply_pos_overlay",
    "find_ranges",
    "get_cached_translation",
    "load_sidecar_seg",
    "nlp_util_scan",
    "pad_display",
    "print_hit_segment",
    "print_occurrences",
    "ranges_to_tok_indices",
    "render_occurrence",
    "render_source_annotations",
    "segment_search_text",
    "empty_corrections",
    "is_refined",
    "list_low_confidence",
    "load_corrections",
    "load_manual_dicts",
    "load_ner_blacklist",
    "mark_refined",
    "ner_blacklist_identity",
    "ner_blacklist_identity_suffix",
    "ner_dict_tags_for_hanlp",
    "ner_entities_from_csv",
    "nlp_digest_for",
    "nlp_digest_for_v2",
    "RENDER_VERSION",
    "normalize_occurrences",
    "read_ner_candidates_csv",
    "resolve_dict_state",
    "resolve_ner_dict_state",
    "reviewed_surfaces",
    "reviewed_surfaces_from_csv",
    "split_lexical_evidence",
    "tok_offsets",
    "upsert_ner_dict_tag",
    "upsert_pos",
    "write_corrections",
    "write_manual_dicts",
]
