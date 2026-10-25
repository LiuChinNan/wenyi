"""核心数据结构：Document → Chapter → Segment。

Segment 是最小可对齐 / 可回填的翻译单元（通常一个段落或一个标题）。
翻译时多个 Segment 组成一个 batch 一起发给模型，模型必须返回等长的译文数组，
据此做句段对齐校验、防止整段漏译。

用 pydantic v2 BaseModel 做校验与序列化；to_dict()/from_dict() 包装保留，
供 runstore 断点续跑与既有调用方使用。
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

# Segment 类型
KIND_TEXT = "text"
KIND_HEADING = "heading"


class Segment(BaseModel):
    """一个可翻译单元。"""

    index: int  # 章内序号（从 0 起）
    source: str  # 原文
    kind: str = KIND_TEXT  # text | heading
    target: str | None = None  # 译文（翻译/润色后填入）
    anchor: str | None = None  # 回填定位标记（EPUB 用占位符 id）
    resource_href: str | None = None  # EPUB: Segment 所属的物理 XHTML 路径
    cont: bool = False  # 超长段被拆分后的续段：回填时并回上一段，不另起段落
    source_annotated: str | None = None  # A2（apply-nlp 渲染）：source 直接 string replace 產物，不覆寫 source
    # 段級潤色旗標（polished 段級解耦模型）：None=遺留段（視為已潤色，polish 遍跳過）；
    # False=已翻譯待潤色；True=已潤色。to_dict/from_dict 自然序列化進 chapters JSON。
    polished: bool | None = None
    meta: dict[str, Any] = Field(default_factory=dict)

    @property
    def eff(self) -> str:
        """显示/LLM 消费入口：优先用内联标注后的 ``source_annotated``，回退原始 ``source``。

        translation/polish/review/qa 的 prompt、风格取样、术语快照统一调它；
        ``_needs_translation`` 仍看 raw ``source``。
        """
        return self.source_annotated or self.source

    def annotated_or_empty(self) -> str:
        """digest 用：``source_annotated`` 或空字符串（None → ""）。

        供 ``nlp_digest_for_v2`` 计算 per-stance 翻译输入戳记（R2）。
        """
        return self.source_annotated or ""

    def to_dict(self) -> dict[str, Any]:
        """序列化为可写入章节状态文件的普通字典。"""
        return self.model_dump()

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Segment:
        """校验普通字典并恢复一个 Segment。"""
        return cls.model_validate(d)


class Chapter(BaseModel):
    """一章：有序的 Segment 列表 + 回填所需的结构信息。"""

    index: int  # 全书章序号（从 0 起）
    title: str = ""
    segments: list[Segment] = Field(default_factory=list)
    href: str | None = None  # EPUB: 逻辑章起始物理资源路径（兼容展示）
    template: str | None = None  # HTML/旧 EPUB: 带占位符的回填模板
    meta: dict[str, Any] = Field(default_factory=dict)

    @property
    def text_segments(self) -> list[Segment]:
        """需要送翻译的非空 Segment。"""
        return [s for s in self.segments if s.source.strip()]

    @property
    def unpolished_segments(self) -> list[Segment]:
        """待润色段：只有明确 ``polished is False`` 才算。

        ``polished`` 旗標的 SSOT 判定（spec: ``backend/polish-pipeline.md`` §3）：
        ``None`` 是遺留段、視為已潤色，不得回填也不得重潤。章末潤色遍與
        translate 的狀態重入共用本屬性，避免同一語義在多處各寫一次。
        """
        return [s for s in self.text_segments if s.polished is False]

    def to_dict(self) -> dict[str, Any]:
        """序列化章节及其全部段落为普通字典。"""
        return self.model_dump()

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Chapter:
        """校验普通字典并恢复一个 Chapter。"""
        return cls.model_validate(d)


class Document(BaseModel):
    """整本书。"""

    title: str = ""
    source_lang: str
    target_lang: str
    fmt: str  # epub | text
    source_path: str = ""
    chapters: list[Chapter] = Field(default_factory=list)
    meta: dict[str, Any] = Field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """序列化整本文档及章节数据为普通字典。"""
        return self.model_dump()

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Document:
        """校验普通字典并恢复一个 Document。"""
        return cls.model_validate(d)
