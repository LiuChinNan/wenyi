"""HanLP 本地 NLP 標註（prepare --nlp 專用，可選功能）。

模型授權：HanLP 程式碼為 Apache-2.0（商用 OK）；zh/ja 預訓練模型為
CC BY-NC-SA 4.0（僅供研究/教學），商用請改用 jieba（MIT）等方案——
本模組不阻擋研究/教學使用，也不把模型授權寫入任何產物。
"""

from __future__ import annotations

from .errors import UnsupportedLanguageError
from .runner import HanLPRunner, analyzer_id_for

__all__ = ["HanLPRunner", "UnsupportedLanguageError", "analyzer_id_for"]
