"""NLP 標註模組的例外類型。"""

from __future__ import annotations


class UnsupportedLanguageError(ValueError):
    """表示 prepare --nlp 遇到 HanLP 未覆蓋的源語言（僅 zh/ja）。"""

    def __init__(self, source_lang: str):
        super().__init__(f"HanLP 不支援源語言：{source_lang}（僅支援 zh / ja）")
        self.source_lang = source_lang


__all__ = ["UnsupportedLanguageError"]
