"""載入 localization-tw 的唯讀規範文件。

這一層只負責「把 vendor 目錄的 9 份文件讀成穩定的 file_id → text 映射」，
不做 stage 選擇、不碰 config、不組 prompt。stage 選擇在 ``manifest.py``。
"""

from __future__ import annotations

import logging
import re
from functools import lru_cache
from pathlib import Path

_LOGGER = logging.getLogger(__name__)

#: vendor 目錄內的固定檔案清單（file_id, 相對路徑）。
#: 這份清單是 SKILL.md:157-168 明列的完整參考集合；不得用 references/*.md
#: glob 取代，否則會漏掉根目錄的 translation-challenges.md / tools-resources.md。
VENDOR_FILES: tuple[tuple[str, str], ...] = (
    ("skill", "SKILL.md"),
    ("vocabulary", "references/vocabulary.md"),
    ("terminology_workflow", "references/terminology-workflow.md"),
    ("linguipedia_cross_strait", "references/linguipedia-cross-strait.md"),
    ("chinese_traditional", "references/chinese-traditional.md"),
    ("english", "references/english.md"),
    ("japanese", "references/japanese.md"),
    ("translation_challenges", "translation-challenges.md"),
    ("tools_resources", "tools-resources.md"),
)
VENDOR_FILE_IDS: tuple[str, ...] = tuple(file_id for file_id, _ in VENDOR_FILES)

_FRONTMATTER = re.compile(r"\A---\n.*?\n---\n", re.DOTALL)


def _read_one(path: Path, *, strip_frontmatter: bool) -> str:
    """讀取單一文件；SKILL.md 才剝除 YAML frontmatter。"""
    text = path.read_text(encoding="utf-8")
    if strip_frontmatter:
        text = _FRONTMATTER.sub("", text, count=1)
    return text


@lru_cache(maxsize=8)
def _load_cached(root: str) -> tuple[tuple[str, str], ...]:
    """依固定順序讀取文件，回傳不可變 tuple 供 lru 快取。"""
    base = Path(root).expanduser()
    loaded: list[tuple[str, str]] = []
    for file_id, relative in VENDOR_FILES:
        path = base / relative
        if not path.is_file():
            _LOGGER.warning("regional reference file missing: %s", path)
            continue
        loaded.append((file_id, _read_one(path, strip_frontmatter=file_id == "skill")))
    return tuple(loaded)


def load_vendor_docs(root: str | Path) -> dict[str, str]:
    """回傳 vendor 文件映射；缺檔逐檔略過，不因單檔缺失而中斷。"""
    return dict(_load_cached(str(Path(root).expanduser())))


def default_vendor_path() -> Path:
    """相鄰 repo 的預設 vendor 路徑；可由 config／env 覆寫。"""
    return (
        Path(__file__).resolve().parents[2].parent
        / "github.ai.translate.localization-tw"
    )


def clear_cache() -> None:
    """清除載入快取（測試與 vendor 更新後使用）。"""
    _load_cached.cache_clear()
