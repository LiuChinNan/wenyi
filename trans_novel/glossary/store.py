"""SQLite 术语库。

两张表：
- glossary：专有名词对照表（source 唯一）。同 source 出现不同 target 时保留当前
  译法，并把候选译法记入 term_conflicts，等待人工裁决。
- term_conflicts：待裁决的译法冲突日志，供人工复核。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import tempfile
import time
import unicodedata
from dataclasses import dataclass, field, replace
from typing import Any

# 术语类型 SSOT（单一来源；prompt 与 store 共用，见 prompts.GLOSSARY_EXTRACTOR_SYSTEM）。
# 既有测试/数据用到 地名/组织，且 prompt 原列 招式，故一并纳入白名单，
# 避免「store 一份 + prompt 一份」两份清单漂移（PRD R1）。
TYPE_PERSON = "人物"
TYPE_TERM = "术语"
TYPE_APPELLATION = "称谓"
TYPE_HONORIFIC = "敬称"
TYPE_SPEECH = "口癖"
TYPE_FIXED_EXPR = "固定表达"
TYPE_PLACE = "地名"
TYPE_ORG = "组织"
TYPE_MOVE = "招式"

# 类型白名单 SSOT（有序，供 prompt 渲染；frozenset 供校验）。
TERM_TYPE_ORDER = (
    TYPE_PERSON, TYPE_PLACE, TYPE_ORG, TYPE_TERM, TYPE_MOVE,
    TYPE_APPELLATION, TYPE_HONORIFIC, TYPE_SPEECH, TYPE_FIXED_EXPR,
)
TERM_TYPES: frozenset[str] = frozenset(TERM_TYPE_ORDER)

_SOURCE_ONLY_TYPES = {TYPE_APPELLATION, TYPE_HONORIFIC, TYPE_SPEECH, TYPE_FIXED_EXPR}

_MAX_TERM_LEN = 64

# 保留日文写法的术语类型白名单（精确匹配 type 字段实际取值，见 design.md 决策 1/3）。
# 仅「口癖」允许 target 含假名：口语习癖/语气词常需保留日语语感，且「口癖」是
# TERM_TYPES 中真实存在的类型，模型输出与白名单精确匹配，闸门可正确放行。
# 其余类型（含 validate_term_claim 归一化后的「术语」）target 必须为台湾繁体中文
# 译法，含假名即结构性错误，由 validate_term_input 拒收。
# 设计原列 {口癖,擬音,術語} 但二者皆不可行：擬音 并非 TERM_TYPES 中的真实类型
# （模型无法输出，会被归一化为「术语」）；「術語」(繁) 与模型实际输出的「术语」(简)
# 不一致，且若把归一化后的「术语」纳入白名单，会使绝大多数 kana target（物品/ITEM/
# TERM 等均归一化为「术语」）被放行，直接瓦解本闸门——故仅保留「口癖」。術語保留
# 日文的需求需先解决 type 归一化问题（见 PRD #2 与 design.md 取捨），非本任务范围。
KEEP_JAPANESE_TYPES = frozenset({"口癖"})


def _has_control_char(text: str) -> bool:
    """判断文本是否含控制字符（C0/C1），防模型输出写入不可见字符。"""
    return any(unicodedata.category(ch) == "Cc" for ch in text)


def _contains_kana(text: str) -> bool:
    """判断文本是否含日文假名（平假名/片假名，含 ヴ）。

    刻意不含长音符「ー」：中文破折号/外来语中文写法可能误伤，且单独「ー」
    无假名语义（design.md 决策 1）。
    """
    return bool(re.search(r"[ぁ-んァ-ンヴ]", text))


@dataclass
class GlossaryTerm:
    source: str
    target: str
    reading: str = ""
    type: str = TYPE_TERM
    gender: str = ""
    aliases: list[str] = field(default_factory=list)
    first_chapter: int | None = None
    note: str = ""
    status: str = "ok"
    provenance: str = "unknown"
    # 人工白名单标记（glossary-review 审校时无条件判 keep）；不入 upsert 写入路径，
    # 仅由 ``set_keep`` 管理，避免常规抽取/合并流程洗掉人工标记。
    keep: bool = False

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> GlossaryTerm:
        """把 SQLite 行转换为术语对象，并恢复 JSON 编码的别名。"""
        return cls(
            source=row["source"],
            target=row["target"],
            reading=row["reading"] or "",
            type=row["type"] or TYPE_TERM,
            gender=row["gender"] or "",
            aliases=json.loads(row["aliases"] or "[]"),
            first_chapter=row["first_chapter"],
            note=row["note"] or "",
            status=row["status"] or "ok",
            provenance=row["provenance"] if "provenance" in row.keys() else "unknown",
            keep=bool(row["keep"]) if "keep" in row.keys() else False,
        )


_CREATE_GLOSSARY_TABLE = """
CREATE TABLE IF NOT EXISTS glossary (
    source        TEXT PRIMARY KEY,
    target        TEXT NOT NULL,
    reading       TEXT,
    type          TEXT,
    gender        TEXT,
    aliases       TEXT,
    first_chapter INTEGER,
    note          TEXT,
    status        TEXT DEFAULT 'ok',
    provenance    TEXT DEFAULT 'unknown',
    updated_at    REAL
)
"""

_SCHEMA = (
    _CREATE_GLOSSARY_TABLE
    + ";"
    + """
CREATE TABLE IF NOT EXISTS term_conflicts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    source          TEXT NOT NULL,
    existing_target TEXT,
    proposed_target TEXT,
    chapter         INTEGER,
    note            TEXT,
    resolved        INTEGER DEFAULT 0,
    created_at      REAL
);
DROP TABLE IF EXISTS translation_memory;
"""
)


def _match_text(text: str) -> str:
    """Normalize width/compatibility forms and case for glossary matching."""
    return unicodedata.normalize("NFKC", text).casefold()


_WORD_BOUNDARY_SCRIPTS = ("LATIN", "GREEK", "CYRILLIC")


def _source_pattern(key: str) -> re.Pattern[str] | None:
    """为空格分词文字构造边界正则；连续书写文字返回 None 使用子串匹配。"""
    if key.isascii():
        return re.compile(rf"(?<![a-z0-9_]){re.escape(key)}(?![a-z0-9_])")

    letters = [char for char in key if char.isalpha()]
    if not letters or not all(
        any(script in unicodedata.name(char, "") for script in _WORD_BOUNDARY_SCRIPTS)
        for char in letters
    ):
        return None

    left_boundary = r"(?<!\w)" if key[0].isalnum() else ""
    right_boundary = r"(?!\w)" if key[-1].isalnum() else ""
    return re.compile(f"{left_boundary}{re.escape(key)}{right_boundary}")


def source_matches_text(source: str, text: str) -> bool:
    """判断术语原文是否出现，并避免空格分词文字命中更长单词。

    CJK 等连续书写文字沿用规范化子串匹配；ASCII、拉丁、希腊和西里尔文字
    检查单词边界，避免 ``Ann`` 命中 ``Anna``、``гад`` 命中 ``гадкий``。
    """
    key = _match_text(source).strip()
    if not key:
        return False
    normalized_text = _match_text(text)
    if pattern := _source_pattern(key):
        return pattern.search(normalized_text) is not None
    return key in normalized_text


_PAREN_SPLIT = re.compile(r"^\s*(.+?)\s*[（(]\s*(.+?)\s*[)）]\s*$")


def split_parenthetical_source(
    source: str, source_text: str
) -> tuple[str, str] | None:
    """清理被污染源：`xxx(yyy)` 形如「原文標籤(譯文標籤)」塞進 source。

    僅當內層 ``xxx`` 真的命中源文（mapping source first）才拆，回傳
    ``(inner, outer)``；否則回 ``None``（合法括號術語不動）。用於提取前哨
    （A）與審校側拆分（C）。
    """
    m = _PAREN_SPLIT.match((source or "").strip())
    if not m:
        return None
    inner, outer = m.group(1).strip(), m.group(2).strip()
    if not inner or not outer:
        return None
    if not source_matches_text(inner, source_text):
        return None
    return inner, outer


def term_match_sources(term: GlossaryTerm) -> list[str]:
    """返回术语在源文中的允许匹配写法。

    称谓、敬称、口癖和固定表达只按完整 source 匹配，避免其裸名 alias
    把带语气/场景的派生译法注入普通称呼；其它实体可同时匹配 aliases。
    """
    if term.type in _SOURCE_ONLY_TYPES:
        return [term.source]
    return [term.source, *term.aliases]


def _source_occurrence_spans(source: str, normalized_text: str) -> list[tuple[int, int]]:
    """返回术语在已规范化文本中的非重叠命中区间。"""
    key = _match_text(source).strip()
    if not key:
        return []
    if pattern := _source_pattern(key):
        return [match.span() for match in pattern.finditer(normalized_text)]

    spans: list[tuple[int, int]] = []
    start = 0
    while (index := normalized_text.find(key, start)) != -1:
        end = index + len(key)
        spans.append((index, end))
        start = end
    return spans


def _merged_occurrence_count(spans: set[tuple[int, int]]) -> int:
    """把 source 与 alias 在同一处产生的重叠命中合并为一次正文提及。"""
    count = 0
    active_end = -1
    for start, end in sorted(spans):
        if start >= active_end:
            count += 1
            active_end = end
        else:
            active_end = max(active_end, end)
    return count


class GlossaryOccurrenceMatcher:
    """复用一份规范化全文，按 source/alias 判断术语是否重复出现。"""

    def __init__(self, text: str):
        self.normalized_text = _match_text(text)

    def recurring_terms(
        self,
        terms: list[GlossaryTerm],
        *,
        min_occurrences: int = 2,
    ) -> list[GlossaryTerm]:
        """筛出 source/alias 在全文累计出现至少指定次数的术语。"""
        if min_occurrences <= 1:
            return GlossaryStore.terms_in(terms, self.normalized_text)

        recurring: list[GlossaryTerm] = []
        for term in terms:
            raw_keys = term_match_sources(term)
            keys = {normalized for key in raw_keys if (normalized := _match_text(key).strip())}
            spans: set[tuple[int, int]] = set()
            for key in keys:
                spans.update(_source_occurrence_spans(key, self.normalized_text))
            if _merged_occurrence_count(spans) >= min_occurrences:
                recurring.append(term)
        return recurring


class GlossaryStore:
    def __init__(self, db_path: str):
        """打开术语数据库并初始化当前版本的表结构。"""
        self.db_path = db_path
        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row
        # 并发写等待，避免 Web 编辑与翻译 worker 同写时报 "database is locked"
        self.conn.execute("PRAGMA busy_timeout = 5000")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.executescript(_SCHEMA)
        # 向后兼容：旧 glossary.db 若无 provenance 列则新增。
        self._add_column_if_missing()
        self.conn.commit()

    def _add_column_if_missing(self) -> None:
        """在旧 glossary.db 上补充缺失列（向后兼容）。"""
        self._add_col_if_missing("provenance", "TEXT DEFAULT 'unknown'")
        self._add_col_if_missing("reading", "TEXT")
        self._add_col_if_missing("type", "TEXT")
        self._add_col_if_missing("gender", "TEXT")
        self._add_col_if_missing("aliases", "TEXT")
        self._add_col_if_missing("first_chapter", "INTEGER")
        # 人工白名单标记：1=审校时无条件判 keep（glossary-review --keep 写入）。
        self._add_col_if_missing("keep", "INTEGER DEFAULT 0")
        self._add_col_if_missing("note", "TEXT")
        self._add_col_if_missing("updated_at", "REAL")

    def _add_col_if_missing(self, col: str, definition: str) -> None:
        """条件性新增单列，列已存在则忽略。"""
        try:
            self.conn.execute(f"ALTER TABLE glossary ADD COLUMN {col} {definition}")
        except sqlite3.OperationalError:
            pass

    def close(self) -> None:
        """关闭底层 SQLite 连接。"""
        self.conn.close()

    @classmethod
    def load_terms_readonly(cls, db_path: str) -> list[GlossaryTerm]:
        """从临时文件快照读取术语，不触碰正式数据库及其 WAL 锁文件。

        ``immutable=1`` 虽不会创建 ``-shm``，却会忽略尚未 checkpoint 的
        已提交 WAL。这里把数据库和现存 WAL 复制到临时目录，再让 SQLite
        在副本上恢复完整视图；副本产生的 ``-shm``/checkpoint 也不会污染
        书籍的正式状态目录。
        """
        with tempfile.TemporaryDirectory(prefix="wenyi-glossary-review-") as directory:
            snapshot_path = f"{directory}/glossary.db"
            wal_path = f"{db_path}-wal"
            snapshot_wal_path = f"{snapshot_path}-wal"

            def signature(path: str) -> tuple[int, int, int, int] | None:
                """返回足以发现复制期间文件变化的轻量签名。"""
                try:
                    stat = os.stat(path)
                except FileNotFoundError:
                    return None
                return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns

            # DB 与 WAL 是两个文件，不能把一次顺序 copy 当作原子快照。复制前后
            # 签名一致才接受；若恰逢 checkpoint/写入则丢弃副本并重试。
            for _attempt in range(5):
                before = signature(db_path), signature(wal_path)
                try:
                    shutil.copy2(db_path, snapshot_path)
                    if before[1] is not None:
                        shutil.copy2(wal_path, snapshot_wal_path)
                    elif os.path.exists(snapshot_wal_path):
                        os.unlink(snapshot_wal_path)
                except FileNotFoundError:
                    continue
                after = signature(db_path), signature(wal_path)
                if before == after:
                    break
            else:
                raise RuntimeError("术语库在只读快照期间持续变化，请稍后重试 Review")

            conn = sqlite3.connect(snapshot_path)
            conn.row_factory = sqlite3.Row
            try:
                rows = conn.execute("SELECT * FROM glossary ORDER BY type, source").fetchall()
                return [GlossaryTerm.from_row(row) for row in rows]
            finally:
                conn.close()

    @classmethod
    def load_active_readonly(cls, db_path: str) -> list[GlossaryTerm]:
        """load_terms_readonly 的变体：过滤掉 status='retired' 的停用条目。

        用于只读快照场景下取「活跃」术语（翻译注入 / 审校扫描），避免噪音/
        已合并条目泄漏进翻译或重复审校。
        """
        return [t for t in cls.load_terms_readonly(db_path) if t.status != "retired"]

    # ── 术语 ──────────────────────────────────────────────────────────────
    def get_term(self, source: str) -> GlossaryTerm | None:
        """按原文精确查询术语；不存在时返回 None。"""
        row = self.conn.execute("SELECT * FROM glossary WHERE source = ?", (source,)).fetchone()
        return GlossaryTerm.from_row(row) if row else None

    def validate_term_input(
        self,
        term: GlossaryTerm,
        *,
        source_text: str | None = None,
        target_text: str | None = None,
        origin: str = "manual",
    ) -> GlossaryTerm:
        """验证并规范化准备写入 glossary.db 的术语；不合法抛 ValueError。

        集中所有 writer（extractor / refiner）的入库前防御：长度上限、
        控制字符拒绝、alias 去重；``origin="extractor"`` 时 alias 必须命中
        源文（避免把模型捏造的别名写进 SSOT）。type/gender 不做白名单强制，
        避免误杀既有合法数据。
        """
        if not (0 < len(term.source) <= _MAX_TERM_LEN):
            raise ValueError(f"invalid_term_source_length:{len(term.source)}")
        if not (0 < len(term.target) <= _MAX_TERM_LEN):
            raise ValueError(f"invalid_term_target_length:{len(term.target)}")
        if _has_control_char(term.source) or _has_control_char(term.target):
            raise ValueError("invalid_term_control_char")

        # target 含假名但类型不在保留白名单 → 结构性错误（target 非中文译法），
        # 拒收而非截断（尊重 LLM 输出保护原则：仅做结构性拒收，不动描述性字段）。
        if _contains_kana(term.target) and term.type not in KEEP_JAPANESE_TYPES:
            raise ValueError(
                f"invalid_term_target_kana_not_whitelisted:"
                f"type={term.type} not in {sorted(KEEP_JAPANESE_TYPES)}"
            )

        cleaned: list[str] = []
        seen: set[str] = set()
        for alias in term.aliases:
            a = alias.strip()
            if not a or len(a) > _MAX_TERM_LEN or a in seen:
                continue
            if _has_control_char(a):
                continue
            if (
                origin == "extractor"
                and source_text is not None
                and not (source_matches_text(a, source_text) or term.source in a)
            ):
                continue
            seen.add(a)
            cleaned.append(a)
        return replace(term, aliases=cleaned)

    def validate_term_claim(
        self,
        term: GlossaryTerm,
        *,
        writer: str,
        expected_source: str | None = None,
        source_evidence: str | None = None,
        target_evidence: str | None = None,
    ) -> GlossaryTerm:
        """集中化术语声明准入：字段校验 + identity binding + 发生性证据 + alias 规则。

        这是 extractor/refiner/manual 三条写入路径的统一入口，内部最终调用
        ``validate_term_input`` 作为最后一道闸。

        Parameters
        ----------
        term: 待写入的术语声明。
        writer: 来源标识，取值 "extractor" | "refiner" | "manual"。
        expected_source: 期望的 source（PK），用于 identity binding。extractor/refiner
            必须提供，防止模型输出换掉 source；manual 可选。
        source_evidence: 源文证据文本。extractor 必须提供，用于 source 发生性校验；
            refiner/manual 不校验发生性。
        target_evidence: 译文证据文本。extractor 必须提供，用于 target 发生性校验；
            refiner/manual 不校验发生性。

        Raises
        ------
        ValueError: 任一校验不通过，错误码与 ``validate_term_input`` 一致。
        """
        # 0) type 白名单强制（R1，08-25-glossary-extract-gates）：
        #    幻覺 type（如「動作」「METAPHER」「TERIM」）归一到「术语」——
        #    選 normalize 而非 reject，因最小改動且保留整條有效術語
        #    （reject 會讓 extractor 直接丟棄該條目）；過量問題由 R3 reviewer
        #    反轉 + R2 結構閘門收口。白名單外一律視為未分類術語。
        if term.type not in TERM_TYPES:
            term = replace(term, type=TYPE_TERM)

        # 1) writer 合法性
        if writer not in ("extractor", "refiner", "manual"):
            raise ValueError(f"invalid_writer:{writer}")

        # 2) identity binding：extractor/refiner 必须显式声明 expected_source 且与 term.source 一致
        if writer in ("extractor", "refiner"):
            if expected_source is None:
                raise ValueError("missing_expected_source")
            if expected_source != term.source:
                raise ValueError("source_mismatch")

        # 3) 发生性证据：仅 extractor 校验 source 是否真实出现在证据文本中
        #    target 发生性由 extract() 的 deterministic gate 负责（检查模型原始输出）；
        #    历史对齐后的 target 可能不在当前批次译文中，不在此处复核。
        if writer == "extractor":
            if source_evidence is None:
                raise ValueError("missing_evidence_text")
            if not source_matches_text(term.source, source_evidence):
                raise ValueError("source_not_in_evidence")

        # 4) 统一走 validate_term_input 做字段级校验（长度、控制字符、alias 清洗）
        #    origin 映射：extractor -> "extractor"，refiner -> "refiner"，manual -> "manual"
        origin_map = {"extractor": "extractor", "refiner": "refiner", "manual": "manual"}
        return self.validate_term_input(
            term,
            source_text=source_evidence if writer == "extractor" else None,
            target_text=None,  # validate_term_input 当前不使用 target_text
            origin=origin_map[writer],
        )

    def upsert_term(
        self,
        term: GlossaryTerm,
        chapter: int | None = None,
        *,
        replace_provisional: bool = False,
    ) -> str:
        """插入或更新术语，返回 'inserted'|'unchanged'|'conflict'|'replaced'。

        同 source 已存在且 target 不同时保留当前译法，把新译法作为候选记录，
        避免自动提取结果在无人确认时改写术语表。

        ``replace_provisional=True``（书级最终 scope 同步）：仅当既有条目为
        抽样热身写入的 ``status='provisional'`` 时，才全量覆写其
        target/reading/gender/aliases/first_chapter/note 并把状态转 ``ok``
        （PROVISIONAL → FINAL）；对 status=ok/conflict 的人工/已核准条目
        绝不覆写 target——不同则记冲突（sacrosanct）。
        """
        try:
            # 锁在读取 existing 之前取得，保证两个连接不会同时基于旧快照决策。
            self.conn.execute("BEGIN IMMEDIATE")
            existing = self.get_term(term.source)
            now = time.time()
            if existing is None:
                self.conn.execute(
                    """INSERT INTO glossary
                       (source,target,reading,type,gender,aliases,first_chapter,note,
                        status,provenance,updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        term.source,
                        term.target,
                        term.reading,
                        term.type,
                        term.gender,
                        json.dumps(term.aliases, ensure_ascii=False),
                        term.first_chapter if term.first_chapter is not None else chapter,
                        term.note,
                        term.status,
                        term.provenance,
                        now,
                    ),
                )
                result = "inserted"
            elif existing.status == "provisional" and replace_provisional:
                # 书级最终 scope 覆写抽样热身占位（PROVISIONAL → FINAL）。
                self.conn.execute(
                    """UPDATE glossary SET target=?, reading=?, gender=?, aliases=?,
                       first_chapter=?, note=?, status='ok', updated_at=? WHERE source=?""",
                    (
                        term.target,
                        term.reading,
                        term.gender,
                        json.dumps(term.aliases, ensure_ascii=False),
                        term.first_chapter if term.first_chapter is not None else chapter,
                        term.note,
                        now,
                        term.source,
                    ),
                )
                result = "replaced"
            elif replace_provisional:
                # FINAL 同步不可改写人工/已核准条目。target 不同时仅记录冲突；
                # target 相同时也不合并 metadata，避免静默改掉人工字段。
                if existing.target != term.target:
                    self._log_conflict(term.source, existing.target, term.target, chapter)
                    self.conn.execute(
                        "UPDATE glossary SET status='conflict', updated_at=? WHERE source=?",
                        (now, term.source),
                    )
                    result = "conflict"
                else:
                    result = "unchanged"
            elif existing.target == term.target:
                # 常规 writer 合并别名 / 补全字段，不算冲突。
                merged_aliases = sorted(set(existing.aliases) | set(term.aliases))
                self.conn.execute(
                    """UPDATE glossary SET reading=COALESCE(NULLIF(?,''),reading),
                       gender=COALESCE(NULLIF(?,''),gender), aliases=?,
                       first_chapter=CASE WHEN ? THEN ? ELSE first_chapter END,
                       note=COALESCE(NULLIF(?,''),note), updated_at=? WHERE source=?""",
                    (
                        term.reading,
                        term.gender,
                        json.dumps(merged_aliases, ensure_ascii=False),
                        replace_provisional,
                        term.first_chapter if term.first_chapter is not None else chapter,
                        term.note,
                        now,
                        term.source,
                    ),
                )
                result = "unchanged"
            else:
                # target 不同：保留当前译法，记录候选译法等待人工裁决。
                self._log_conflict(term.source, existing.target, term.target, chapter)
                self.conn.execute(
                    "UPDATE glossary SET status='conflict', updated_at=? WHERE source=?",
                    (now, term.source),
                )
                result = "conflict"
            self.conn.commit()
            return result
        except Exception:
            self.conn.rollback()
            raise

    def _log_conflict(self, source, existing_target, proposed_target, chapter):
        """在当前事务中记录一次候选译法冲突。"""
        self.conn.execute(
            """INSERT INTO term_conflicts
               (source,existing_target,proposed_target,chapter,created_at)
               VALUES (?,?,?,?,?)""",
            (source, existing_target, proposed_target, chapter, time.time()),
        )

    def resolve_term(self, source: str, target: str) -> bool:
        """人工裁定最终译法并恢复正常状态，返回术语是否存在。"""
        cur = self.conn.execute(
            "UPDATE glossary SET target=?, status='ok', provenance='human', updated_at=? WHERE source=?",
            (target, time.time(), source),
        )
        self.conn.commit()
        return cur.rowcount > 0

    def set_term_field(self, source: str, field: str, value: str) -> bool:
        """人工显式覆写术语字段（Q6 2026-08-15：glossary set 命令）。

        与 ``upsert_term`` 的 COALESCE 语意不同：set 是**显式覆写**
        （不合并、不冲突、不 COALESCE）——主上裁示 ``glossary set TERM
        --gender 女`` 直接改字段。gender 值域 ``男/女/未知``（Q6 定案）。
        返回术语是否存在（False = 无此术语，未写入）。
        """
        if field == "gender" and value not in ("男", "女", "未知"):
            raise ValueError(f"invalid_gender:{value}")
        if field not in ("target", "reading", "type", "gender", "note"):
            raise ValueError(f"invalid_field:{field}")
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            cur = self.conn.execute(
                f"UPDATE glossary SET {field}=?, provenance='human', updated_at=? WHERE source=?",
                (value, time.time(), source),
            )
            self.conn.commit()
            return cur.rowcount > 0
        except Exception:
            self.conn.rollback()
            raise

    def all_terms(self) -> list[GlossaryTerm]:
        """按术语类型和原文排序返回全部术语。"""
        rows = self.conn.execute("SELECT * FROM glossary ORDER BY type, source").fetchall()
        return [GlossaryTerm.from_row(r) for r in rows]

    def terms_active(self) -> list[GlossaryTerm]:
        """返回未停用（status != 'retired'）的全部术语，供翻译注入与审校扫描。

        retired 为软删除的噪音/已合并条目，不应再注入翻译 prompt，也不应在
        glossary-review / glossary-merge 中重复审校。provisional 草稿保留
        （由 terms_in 与各消费方自行决定是否注入）。
        """
        rows = self.conn.execute(
            "SELECT * FROM glossary WHERE status != 'retired' ORDER BY type, source"
        ).fetchall()
        return [GlossaryTerm.from_row(r) for r in rows]

    def delete_term(self, source: str) -> bool:
        """删除指定原文术语（purge 用）。返回是否有行被删。"""
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            self.conn.execute("DELETE FROM glossary WHERE source=?", (source,))
            rowcount = self.conn.total_changes
            self.conn.commit()
            return rowcount > 0
        except Exception:
            self.conn.rollback()
            raise

    def set_keep(self, source: str, kept: bool) -> bool:
        """设置人工白名单标记（keep=1/0）；返回是否有行被改（False = 无此术语）。

        白名单是 glossary-review 审校的人工覆盖 SSOT：标记持久化在库中，
        后续每次审校自动生效，无需重复传参。仅此方法与 ``--unkeep`` 写入。
        """
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            cur = self.conn.execute(
                "UPDATE glossary SET keep=?, updated_at=? WHERE source=?",
                (1 if kept else 0, time.time(), source),
            )
            self.conn.commit()
            return cur.rowcount > 0
        except Exception:
            self.conn.rollback()
            raise

    def retire_term(self, source: str, note_append: str | None = None) -> bool:
        """把指定原文术语标记为停用（status='retired'），不物理删除。

        供 glossary-review --apply 与 glossary-merge --apply 使用：噪音/被合并
        条目标记停用而非删除，保留历史译法与人工复核可能。``note_append`` 给定时
        追加到现有 note（换行连接）。返回是否有行被改（False = 无此术语）。
        """
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            existing = self.get_term(source)
            if existing is None:
                self.conn.rollback()
                return False
            new_note = existing.note
            if note_append:
                new_note = f"{existing.note}\n{note_append}" if existing.note else note_append
            cur = self.conn.execute(
                "UPDATE glossary SET status='retired', note=?, updated_at=? WHERE source=?",
                (new_note, time.time(), source),
            )
            self.conn.commit()
            return cur.rowcount > 0
        except Exception:
            self.conn.rollback()
            raise

    def merge_absorb(
        self,
        canonical_source: str,
        *,
        aliases: list[str] | None = None,
        reading: str | None = None,
        note_append: str | None = None,
        target: str | None = None,
    ) -> bool:
        """canonical 条目吸收合并成员的独有别名/reading/note；target 冲突仅记冲突不覆写。

        供 glossary-merge --apply 使用：canonical 保留当前 target（若 LLM 建议
        target 不同则记 term_conflicts 待人工裁决，不直接覆写），吸收成员独有
        aliases（追加去重）、缺失的 reading、以及合并理由 note 片段。返回是否有
        行被改（False = 无此 canonical 条目）。不物理删除任何条目。
        """
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            existing = self.get_term(canonical_source)
            if existing is None:
                self.conn.rollback()
                return False
            now = time.time()
            new_aliases = list(existing.aliases)
            for a in aliases or []:
                a = (a or "").strip()
                if (
                    a
                    and a not in new_aliases
                    and len(a) <= _MAX_TERM_LEN
                    and not _has_control_char(a)
                ):
                    new_aliases.append(a)
            new_reading = existing.reading or (reading or "")
            new_note = existing.note
            if note_append:
                new_note = (
                    f"{existing.note}\n{note_append}" if existing.note else note_append
                )
            # target 冲突：记 term_conflicts，不覆写 canonical target
            if target is not None and target and target != existing.target:
                self._log_conflict(canonical_source, existing.target, target, None)
            self.conn.execute(
                "UPDATE glossary SET reading=?, aliases=?, note=?, updated_at=? "
                "WHERE source=?",
                (
                    new_reading,
                    json.dumps(new_aliases, ensure_ascii=False),
                    new_note,
                    now,
                    canonical_source,
                ),
            )
            self.conn.commit()
            return True
        except Exception:
            self.conn.rollback()
            raise

    @staticmethod
    def terms_in(terms: list[GlossaryTerm], text: str) -> list[GlossaryTerm]:
        """从给定术语列表里筛出 source 或任一别名在 text 中出现的项。

        与 terms_in_text 同义，但接受预取的术语快照，避免逐批重复查库（章内术语表不变）。

        跳过 ``status='provisional'`` 的草稿（抽样热身写入、尚未经书级 reduce
        确认的占位）；``ok``（已确认）与 ``conflict``（保留现译待裁决）照常
        注入。provisional 草稿仍留在 ``all_terms()`` 供 ``glossary list``
        检视与人工 ``resolve`` 收敛。
        """
        out: list[GlossaryTerm] = []
        normalized_text = _match_text(text)
        for term in terms:
            if term.status == "provisional":
                continue
            # 称谓/口癖/固定表达是带语气或场景的派生写法，不能因为 alias
            # 命中裸名就把派生译法注入到普通称呼处。
            keys = term_match_sources(term)
            if any(source_matches_text(k, normalized_text) for k in keys):
                out.append(term)
        return out

    @staticmethod
    def recurring_terms(
        terms: list[GlossaryTerm],
        text: str,
        *,
        min_occurrences: int = 2,
    ) -> list[GlossaryTerm]:
        """筛出 source/alias 在全文累计出现至少指定次数的术语。

        称谓、敬称、口癖和固定表达只按 source 统计，避免裸名 alias 让派生表达
        被误判为高频。其它类型会合并 source 与去重后的 aliases 出现次数。
        """
        return GlossaryOccurrenceMatcher(text).recurring_terms(
            terms,
            min_occurrences=min_occurrences,
        )

    def terms_in_text(self, text: str) -> list[GlossaryTerm]:
        """返回 source 或任一别名在 text 中出现的术语（注入翻译 prompt 用）。"""
        return self.terms_in(self.all_terms(), text)

    def mark_conflicts_resolved(self, source: str) -> None:
        """把指定原文术语的全部未决冲突标记为已处理。"""
        self.conn.execute("UPDATE term_conflicts SET resolved=1 WHERE source=?", (source,))
        self.conn.commit()

    def open_conflicts(self) -> list[dict[str, Any]]:
        """按发生时间返回仍待人工裁决的冲突记录。"""
        rows = self.conn.execute(
            "SELECT * FROM term_conflicts WHERE resolved=0 ORDER BY created_at"
        ).fetchall()
        return [dict(r) for r in rows]

    def stats(self) -> dict[str, int]:
        """返回术语数和未决冲突数。"""
        g = self.conn.execute("SELECT COUNT(*) FROM glossary").fetchone()[0]
        c = self.conn.execute("SELECT COUNT(*) FROM term_conflicts WHERE resolved=0").fetchone()[0]
        return {"terms": g, "open_conflicts": c}
