"""單一雙向 regional 參考詞庫（sqlite3）。

lean schema：``regional_terms(pair, source, target, domain)``，以 ``pair``
區分 ``zh->zh_TW`` 與 ``ja->zh_TW``。DB 是可重建 artifact；``seed_from_vendor``
全量重建，不在 runtime 修改。
"""

from __future__ import annotations

import logging
import re
import sqlite3
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

_LOGGER = logging.getLogger(__name__)

SCHEMA_VERSION = 1
ALLOWED_PAIRS = ("zh->zh_TW", "ja->zh_TW")
MAX_KEY_LEN = 64

_SCHEMA = """
CREATE TABLE IF NOT EXISTS regional_terms (
  pair   TEXT NOT NULL,
  source TEXT NOT NULL,
  target TEXT NOT NULL,
  domain TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (pair, source, target)
)
"""

_KANA = re.compile(r"[ぁ-んァ-ヶ]")
_JAPANESE_ANNOTATION = re.compile(r"[（(][^）)]*[ぁ-んァ-ヶ々][^）)]*[)）]")
_MISSING_WARNED: set[str] = set()


def _simplified(text: str) -> str | None:
    """把 vendor 的繁體來源寫法轉成簡體變體；缺 zhconv 時回 None。

    vendor 詞表的「大陸用語」欄是繁體字（例如 ``軟件``），但 zh->zh_TW 的
    實際來源常是簡體（``软件``）。build 時多存一份簡體寫法，runtime 只做
    字面匹配，不引入轉換依賴。
    """
    try:
        from zhconv import convert
    except ImportError:
        return None
    converted = convert(text, "zh-cn")
    return converted if converted and converted != text else None


def _source_variants(source: str) -> Iterator[str]:
    """原始寫法 + 簡體變體（若可得）。"""
    yield source
    simplified = _simplified(source)
    if simplified:
        yield simplified


@dataclass(frozen=True)
class RegionalTerm:
    """一筆可注入 prompt 的參考對照。"""

    pair: str
    source: str
    target: str
    domain: str = ""


def _connect(db_path: str | Path, *, create: bool) -> sqlite3.Connection:
    """開啟 sqlite；create=False 時呼叫方必須先確認檔案存在。"""
    path = Path(db_path).expanduser()
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def _ensure_schema(conn: sqlite3.Connection) -> None:
    """建立 lean schema；呼叫方負責先清空舊表。"""
    conn.executescript(_SCHEMA)
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    conn.commit()


def _schema_ready(conn: sqlite3.Connection) -> bool:
    """檢查版本與表存在；舊 schema 不自動遷移。"""
    try:
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if version != SCHEMA_VERSION:
            return False
        conn.execute("SELECT 1 FROM regional_terms LIMIT 1").fetchone()
    except sqlite3.Error:
        return False
    return True


def _split_variants(value: str) -> list[str]:
    """把 vendor 表格的「A / B」拆成獨立寫法；空值與破折號跳過。"""
    variants: list[str] = []
    for raw in re.split(r"\s*[/／]\s*", value or ""):
        item = raw.strip()
        if not item or item in {"—", "-", "－"}:
            continue
        variants.append(item)
    return variants


def _is_valid_row(pair: str, source: str, target: str) -> bool:
    """鍵長、空值與 target 語言不變量；不合法直接丟棄。"""
    if pair not in ALLOWED_PAIRS:
        return False
    if not source or not target:
        return False
    if len(source) > MAX_KEY_LEN or len(target) > MAX_KEY_LEN:
        return False
    if any(ord(char) < 32 for char in source + target):
        return False
    if _KANA.search(target) or "々" in target or _JAPANESE_ANNOTATION.search(target):
        return False
    return True


def _iter_markdown_tables(path: Path) -> Iterator[tuple[str, dict[str, str]]]:
    """逐列讀出 Markdown 表格；domain 取最近一個 ## 標題。"""
    heading = ""
    headers: list[str] | None = None
    in_table = False
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if line.startswith("## "):
            heading = line[3:].strip()
            headers = None
            in_table = False
            continue
        if not line.startswith("|"):
            headers = None
            in_table = False
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if not in_table:
            headers = cells
            in_table = True
            continue
        if all(set(cell) <= {"-", ":", " "} for cell in cells):
            continue
        if headers is None or len(cells) != len(headers):
            continue
        yield heading, dict(zip(headers, cells, strict=False))


def _column(headers: dict[str, str], needle: str) -> str | None:
    for key in headers:
        if needle in key:
            return headers[key]
    return None


def _vocabulary_rows(root: Path) -> Iterator[tuple[str, str, str, str]]:
    path = root / "references/vocabulary.md"
    for domain, row in _iter_markdown_tables(path):
        source_text = _column(row, "避免使用")
        target_text = _column(row, "臺灣正確用語")
        if not source_text or not target_text:
            continue
        for source in _split_variants(source_text):
            for source_form in _source_variants(source):
                for target in _split_variants(target_text):
                    yield "zh->zh_TW", source_form, target, domain


def _linguipedia_rows(root: Path) -> Iterator[tuple[str, str, str, str]]:
    path = root / "references/linguipedia-cross-strait.md"
    for domain, row in _iter_markdown_tables(path):
        source_text = _column(row, "大陸用語")
        target_text = _column(row, "臺灣用語")
        if not source_text or not target_text:
            continue
        for source in _split_variants(source_text):
            for source_form in _source_variants(source):
                for target in _split_variants(target_text):
                    yield "zh->zh_TW", source_form, target, domain


def seed_from_vendor(db_path: str | Path, vendor_path: str | Path) -> dict[str, int]:
    """全量重建 DB，回傳每個 pair 的列數。

    只 seed ``zh->zh_TW``；``ja->zh_TW`` 沒有 vendor 結構化對照，必須由
    curated/test-fixture 另行寫入，不在此偽造。
    """
    root = Path(vendor_path).expanduser()
    if not (root / "references/vocabulary.md").is_file():
        raise FileNotFoundError(f"vendor vocabulary.md 不存在：{root}")
    if not (root / "references/linguipedia-cross-strait.md").is_file():
        raise FileNotFoundError(f"vendor linguipedia-cross-strait.md 不存在：{root}")
    if _simplified("軟件") is None:
        _LOGGER.warning(
            "zhconv 未安裝；regional DB 只含 vendor 繁體來源寫法，簡體來源可能漏命中"
        )

    unique: dict[tuple[str, str, str], tuple[str, str, str, str]] = {}
    for pair, source, target, domain in (
        *_vocabulary_rows(root),
        *_linguipedia_rows(root),
    ):
        if not _is_valid_row(pair, source, target):
            continue
        key = (pair, source, target)
        previous = unique.get(key)
        if previous is None or (not previous[3] and domain):
            unique[key] = (pair, source, target, domain)

    rows = sorted(unique.values(), key=lambda item: (item[0], item[1], item[2], item[3]))
    conn = _connect(db_path, create=True)
    try:
        _ensure_schema(conn)
        # 只替換 zh->zh_TW；保留 curated ja->zh_TW，避免 regional-build
        # 靜默刪掉人工資料。ja 由 seed_rows/curated 另行維護。
        conn.execute("DELETE FROM regional_terms WHERE pair = ?", ("zh->zh_TW",))
        conn.executemany(
            "INSERT OR IGNORE INTO regional_terms (pair, source, target, domain) "
            "VALUES (?, ?, ?, ?)",
            rows,
        )
        conn.commit()
        counts: dict[str, int] = {}
        for pair, count in conn.execute(
            "SELECT pair, COUNT(*) FROM regional_terms GROUP BY pair ORDER BY pair"
        ):
            counts[str(pair)] = int(count)
        return counts
    finally:
        conn.close()


def count_rows(db_path: str | Path) -> dict[str, int]:
    """回傳 DB 內各 pair 列數；DB 不可用時回空映射。"""
    path = Path(db_path).expanduser()
    if not path.is_file():
        return {}
    conn = _connect(path, create=False)
    try:
        if not _schema_ready(conn):
            return {}
        return {
            str(pair): int(count)
            for pair, count in conn.execute(
                "SELECT pair, COUNT(*) FROM regional_terms GROUP BY pair ORDER BY pair"
            )
        }
    finally:
        conn.close()


def _normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def _matches(source: str, normalized_text: str) -> bool:
    """ASCII 詞用邊界，CJK 用子串；與 glossary 的匹配語意一致。"""
    key = _normalize(source).strip()
    if not key:
        return False
    if key.isascii():
        pattern = re.compile(rf"(?<![a-z0-9_]){re.escape(key)}(?![a-z0-9_])")
        return pattern.search(normalized_text) is not None
    return key in normalized_text


def rows_in(
    db_path: str | Path,
    pair: str,
    text: str,
    limit: int = 20,
) -> list[RegionalTerm]:
    """回傳指定 pair 中 source 命中 text 的列；DB 不可用時回空 list。"""
    if pair not in ALLOWED_PAIRS or not text:
        return []
    if limit <= 0:
        return []
    path = Path(db_path).expanduser()
    if not path.is_file():
        key = str(path)
        if key not in _MISSING_WARNED:
            _MISSING_WARNED.add(key)
            _LOGGER.warning("regional DB 不存在，rows 注入停用：%s", path)
        return []
    conn = _connect(path, create=False)
    try:
        if not _schema_ready(conn):
            _LOGGER.warning("regional DB schema 不相容，忽略：%s", path)
            return []
        normalized_text = _normalize(text)
        matches: list[RegionalTerm] = []
        for row in conn.execute(
            "SELECT pair, source, target, domain FROM regional_terms "
            "WHERE pair = ? ORDER BY rowid",
            (pair,),
        ):
            term = RegionalTerm(
                pair=str(row["pair"]),
                source=str(row["source"]),
                target=str(row["target"]),
                domain=str(row["domain"] or ""),
            )
            if _matches(term.source, normalized_text):
                matches.append(term)
                if len(matches) >= limit:
                    break
        return matches
    except sqlite3.Error as error:
        _LOGGER.warning("regional DB 查詢失敗：%s", error)
        return []
    finally:
        conn.close()


def seed_rows(db_path: str | Path, rows: Iterable[RegionalTerm]) -> int:
    """直接寫入 curated/test-fixture 列（主要供 ja->zh_TW 測試與人工 curated）。"""
    conn = _connect(db_path, create=True)
    try:
        _ensure_schema(conn)
        inserted = 0
        for term in rows:
            if not _is_valid_row(term.pair, term.source, term.target):
                continue
            cur = conn.execute(
                "INSERT OR IGNORE INTO regional_terms (pair, source, target, domain) "
                "VALUES (?, ?, ?, ?)",
                (term.pair, term.source, term.target, term.domain),
            )
            inserted += cur.rowcount
        conn.commit()
        return inserted
    finally:
        conn.close()
