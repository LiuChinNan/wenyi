"""EPUB 模板回填、目录重写、资源复制和新 EPUB 构建。

负责在原 EPUB ZIP 上按物理资源回填译文、精确替换 NCX/NAV 目录标题、
更新 OPF 元数据和语言代码；也负责从 TXT/FB2 章节或 HTML 模板新建 EPUB。
"""

from __future__ import annotations

import os
import re
import zipfile
from html import escape

from bs4 import BeautifulSoup, UnicodeDammit
from bs4.element import Tag
from bs4.exceptions import ParserRejectedMarkup

from ..ingest.epub_toc import nav_root_list, nav_toc_scopes
from ..ingest.fb2_reader import read_fb2_binaries
from ..ingest.models import Chapter, Segment
from ..pipeline.runstore import RunStore
from .dialog_render import (
    DIALOG_CLASS,
    DIALOG_CSS,
    bubble_groups,
    chapter_paragraph_bubbles,
    dialog_fieldset,
)
from .editor_notes_render import (
    NOTE_CARD_CLASS,
    NOTE_CSS,
    chapter_note_cards,
    epub_note_cards_by_anchor,
)
from .html_renderer import (
    _BILINGUAL_CSS,
    _BILINGUAL_STYLE_ID,
    _NARRATION_CSS,
    _NARRATION_STYLE_ID,
    _build_source_anchor_ids,
    _index_soup_ids,
    _render_chapter_html,
    _render_paragraph_html,
    _render_segments_html,
    _segment_render_maps,
)
from .html_resources import (
    _IMAGE_EXTENSION_BY_TYPE,
    _package_html_resources,
    _template_resource_source,
)
from .writer_common import (
    _ch_title,
    _epub_lang,
    _export_book_title,
    _manifest_target_lang,
    _merged_paragraphs,
    _sanitize_filename,
)

# XHTML/HTML 文件扩展名，用于判断 ZIP 条目是否需要回填
_HTML_EXTS = (".xhtml", ".html", ".htm")

# 竖排排版标记：检测 writing-mode、page-progression-direction 和 vrtl 类名
_VERTICAL_MARKERS = (
    re.compile(
        rb"(?:-epub-|-webkit-)?writing-mode\s*:\s*(?:vertical-rl|vertical-lr|tb-rl)",
        re.IGNORECASE,
    ),
    re.compile(
        rb"page-progression-direction\s*=\s*['\"]rtl['\"]",
        re.IGNORECASE,
    ),
    re.compile(
        rb"\bclass\s*=\s*['\"][^'\"]*\bvrtl\b",
        re.IGNORECASE,
    ),
)
_HORIZONTAL_OVERRIDE_ID = "trans-novel-horizontal-override"
# 对话泡泡 / 编者注记卡片的样式表 id（注入幂等判定用）。
_DIALOG_STYLE_ID = "tn-dialog-style"
_NOTE_STYLE_ID = "tn-note-style"
_XML_ENCODING = re.compile(
    r"(<\?xml[^>]*\bencoding\s*=\s*)(['\"])[^'\"]+\2",
    re.IGNORECASE,
)


# ── 路径与属性辅助 ─────────────────────────────────────────────────────────────
def _base_no_frag(href: str) -> str:
    """取 href 的文件名（去目录、去 #锚点），用于跨文件相对路径匹配。"""
    return os.path.basename((href or "").split("#", 1)[0])


def _attr_str(value: object) -> str:
    """把 BeautifulSoup 属性安全收窄为字符串。"""
    return value if isinstance(value, str) else ""


# ── OPF 元数据 ─────────────────────────────────────────────────────────────────
def _rewrite_opf_metadata(
    data: bytes,
    *,
    book_title: str,
    lang: str,
    force_horizontal: bool,
) -> bytes:
    """更新 OPF 元数据：标记 Wenyi 版本及语言，译后语言改为目标语言。"""
    try:
        soup = BeautifulSoup(data, "xml")
        if book_title:
            title_el = soup.find("dc:title") or soup.find("title")
            if title_el is not None:
                title_el.clear()
                title_el.append(book_title)

        lang_el = soup.find("dc:language") or soup.find("language")
        if lang_el is None:
            metadata = soup.find("metadata")
            if metadata is not None:
                lang_el = soup.new_tag("dc:language")
                metadata.append(lang_el)
        if lang_el is not None:
            lang_el.clear()
            lang_el.append(lang)

        if force_horizontal:
            for spine in soup.find_all("spine"):
                spine["page-progression-direction"] = "ltr"
        return soup.encode()
    except (ParserRejectedMarkup, UnicodeError, ValueError):
        return data


def _epub_looks_vertical(zf: zipfile.ZipFile) -> bool:
    """粗略检测 EPUB 是否声明了竖排排版。"""
    for info in zf.infolist():
        low = info.filename.lower()
        if not low.endswith((".opf", ".css", ".xhtml", ".html", ".htm")):
            continue
        try:
            data = zf.read(info.filename)
        except (
            EOFError,
            KeyError,
            NotImplementedError,
            OSError,
            RuntimeError,
            zipfile.BadZipFile,
        ):
            data = b""
        if any(marker.search(data) for marker in _VERTICAL_MARKERS):
            return True
    return False


def _rewrite_html_document(
    data: bytes | str,
    *,
    lang: str,
    force_horizontal: bool,
    bilingual: bool = False,
    narration: bool = False,
) -> bytes:
    """给 XHTML/HTML 写入译后语言；必要时注入横排覆盖样式/双语原文样式/排版基线。"""
    try:
        if isinstance(data, bytes):
            text = UnicodeDammit(data).unicode_markup
            if text is None:
                text = data.decode("utf-8", errors="replace")
        else:
            text = data
        soup = BeautifulSoup(text, "html.parser")
        html = soup.find("html")
        if html is None:
            return text.encode("utf-8")
        html["lang"] = lang
        html["xml:lang"] = lang
        classes = html.get("class")
        if isinstance(classes, list) and "vrtl" in classes:
            html["class"] = " ".join(str(c) for c in classes if c != "vrtl")

        if force_horizontal and soup.find(id=_HORIZONTAL_OVERRIDE_ID) is None:
            head = soup.find("head")
            if head is None:
                head = soup.new_tag("head")
                html.insert(0, head)
            style = soup.new_tag("style", id=_HORIZONTAL_OVERRIDE_ID)
            style.string = (
                "html, body { "
                "writing-mode: horizontal-tb !important; "
                "-epub-writing-mode: horizontal-tb !important; "
                "-webkit-writing-mode: horizontal-tb !important; "
                "direction: ltr !important; "
                "text-orientation: mixed !important; "
                "} "
                '.vrtl, .vertical, [class*="vrtl"] { '
                "writing-mode: horizontal-tb !important; "
                "-epub-writing-mode: horizontal-tb !important; "
                "-webkit-writing-mode: horizontal-tb !important; "
                "direction: ltr !important; "
                "}"
            )
            head.append(style)

        if bilingual and soup.find(id=_BILINGUAL_STYLE_ID) is None:
            head = soup.find("head")
            if head is None:
                head = soup.new_tag("head")
                html.insert(0, head)
            style = soup.new_tag("style", id=_BILINGUAL_STYLE_ID)
            style.string = _BILINGUAL_CSS
            head.append(style)
        _inject_render_styles(soup, text, narration=narration)
        output = _XML_ENCODING.sub(r'\1"utf-8"', str(soup))
        return output.encode("utf-8")
    except (ParserRejectedMarkup, UnicodeError, ValueError):
        return data if isinstance(data, bytes) else data.encode("utf-8")


def _needed_render_styles(
    html_fragment: str, *, narration: bool = False
) -> list[tuple[str, str]]:
    """返回该片段實際用到的 ``(style_id, css)`` 清單；未命中回空 list。

    這是「哪些樣式要注入」的唯一判定點：模板回填（改既有 DOM）與章節重建
    （拼字串）兩條路徑共用同一套嗅探規則，避免各自維護一份命中條件而漂移。

    用內容嗅探而不是事前簿記受影響的檔案名：需要樣式的 XHTML 集合就等於實際
    產出對應標記的集合，兩者天然同步。（注記層關閉時泡泡/卡片零注入的性質仍在，
    但「關閉注記 → 輸出逐位元組不變」**已不成立**：排版基線會改寫每個重新渲染的
    章節檔，見 PRD R14–R17。）

    嗅探串帶 ``tn-`` 前綴類名，避免把原書自帶的 ``<fieldset>`` 誤判成我們的泡泡。

    ``narration=True`` 時無條件附上地の文首行縮排樣式——它與「有沒有對話/注記」
    無關，是每次重新渲染章節時的排版基線（呼叫方只在實際渲染過的檔案傳 True）。
    """
    wanted: list[tuple[str, str]] = []
    if narration:
        wanted.append((_NARRATION_STYLE_ID, _NARRATION_CSS))
    # 前綴比對（不含收尾引號）：匿名泡泡的 class 是 `tn-dlg tn-dlg--anon`，
    # 用 `class="tn-dlg"` 完整比對會漏掉它們 → 那批檔案不注入樣式。
    if f'class="{DIALOG_CLASS}' in html_fragment:
        wanted.append((_DIALOG_STYLE_ID, DIALOG_CSS))
    if f'class="{NOTE_CARD_CLASS}' in html_fragment:
        wanted.append((_NOTE_STYLE_ID, NOTE_CSS))
    return wanted


def _inject_render_styles(soup: BeautifulSoup, text: str, *, narration: bool = False) -> None:
    """按内容命中情况把樣式表注入既有 DOM 的 ``<head>``（冪等）。"""
    html = soup.find("html")
    if not isinstance(html, Tag):
        return
    for style_id, css in _needed_render_styles(text, narration=narration):
        if soup.find(id=style_id) is not None:
            continue
        head = soup.find("head")
        if head is None:
            head = soup.new_tag("head")
            html.insert(0, head)
        style = soup.new_tag("style", id=style_id)
        style.string = css
        head.append(style)


# ── 目录（TOC）回填 ──────────────────────────────────────────────────────────────
def _direct_child(parent: Tag | BeautifulSoup, name: str) -> Tag | None:
    """返回 ``parent`` 的首个指定直接子元素。"""
    child = parent.find(name, recursive=False)
    return child if isinstance(child, Tag) else None


def _nav_label_nodes(soup: BeautifulSoup) -> list[tuple[Tag, str]]:
    """按 reader 的 preorder 规则列出 EPUB3 TOC 条目标签及原始 href。

    每个 TOC ``li`` 优先取直接子 ``a``，其次取直接子 ``span``；没有这两种
    标签的 ``li`` 不计入 ``node_index``。分组 ``span`` 也属于可翻译目录项，
    但没有内容目标。嵌套列表递归处理，以保证编号与解析阶段完全一致。
    """
    labels: list[tuple[Tag, str]] = []

    def walk_list(ordered_list: Tag) -> None:
        for child in ordered_list.children:
            if not isinstance(child, Tag) or child.name != "li":
                continue
            label = _direct_child(child, "a") or _direct_child(child, "span")
            if label is not None:
                labels.append((label, _attr_str(label.get("href"))))
            nested = _direct_child(child, "ol")
            if nested is not None:
                walk_list(nested)

    for scope in nav_toc_scopes(soup):
        root = nav_root_list(scope)
        if root is not None:
            walk_list(root)
    return labels


def _ncx_nav_points(soup: BeautifulSoup) -> list[Tag]:
    """按 reader 的直接子节点 preorder 规则列出 NCX ``navPoint``。"""
    nav_map = soup.find("navMap")
    if not isinstance(nav_map, Tag):
        return []
    points: list[Tag] = []

    def walk(parent: Tag) -> None:
        for child in parent.children:
            if not isinstance(child, Tag) or child.name != "navPoint":
                continue
            points.append(child)
            walk(child)

    walk(nav_map)
    return points


def _translated_toc_title(entry: dict[str, object]) -> str:
    """返回一个目录条目的有效译名，缺失时回退原标题。"""
    value = entry.get("title_translated") or entry.get("title")
    return value.strip() if isinstance(value, str) else ""


def _indexed_toc_entries(
    entries: list[dict[str, object]], toc_path: str
) -> dict[int, dict[str, object]]:
    """按 ``toc_path + node_index`` 建立目录节点的精确索引。"""
    indexed: dict[int, dict[str, object]] = {}
    for entry in entries:
        if entry.get("toc_path") != toc_path:
            continue
        node_index = entry.get("node_index")
        if isinstance(node_index, int) and node_index >= 0:
            indexed[node_index] = entry
    return indexed


def _rewrite_toc(
    data: bytes,
    entries: list[dict[str, object]],
    *,
    is_ncx: bool,
    toc_path: str = "",
) -> bytes:
    """回填 NCX/NAV 的可见标题，同时原样保留 ``src``/``href``。

    按 ``toc_path + node_index`` 定位节点；同一 XHTML 的多个片段可有不同译名，
    也不会因不同目录下的同名文件互相覆盖。无匹配条目时保留原标题。
    """
    try:
        exact_entries = _indexed_toc_entries(entries, toc_path)
        if is_ncx:
            soup = BeautifulSoup(data, "xml")
            for node_index, nav_point in enumerate(_ncx_nav_points(soup)):
                nav_label = _direct_child(nav_point, "navLabel")
                label = nav_label.find("text") if nav_label is not None else None
                if not isinstance(label, Tag):
                    continue
                entry = exact_entries.get(node_index)
                if entry is None:
                    continue
                content = _direct_child(nav_point, "content")
                raw_src = _attr_str(content.get("src")) if content else ""
                expected = entry.get("raw_href")
                if isinstance(expected, str) and expected != raw_src:
                    # 源 EPUB 与状态记录不一致时宁可保留原标题，也不改错节点。
                    continue
                title = _translated_toc_title(entry)
                if title:
                    label.clear()
                    label.append(title)
            return soup.encode()

        # EPUB3 nav.xhtml：仅枚举 epub:type="toc" 范围内的直接 li 标签。
        soup = BeautifulSoup(data, "html.parser")
        for node_index, (label, raw_href) in enumerate(_nav_label_nodes(soup)):
            entry = exact_entries.get(node_index)
            if entry is None:
                continue
            expected = entry.get("raw_href")
            if isinstance(expected, str) and expected != raw_href:
                continue
            title = _translated_toc_title(entry)
            if title:
                label.clear()
                label.append(title)
        return str(soup).encode("utf-8")
    except (ParserRejectedMarkup, UnicodeError, ValueError):
        return data


# ── 物理资源与 Segment 映射 ──────────────────────────────────────────────────────
def _epub_resource_specs(meta: dict[str, object]) -> list[tuple[int, str]]:
    """读取新状态中的物理 XHTML 清单，过滤损坏或重复的记录。"""
    raw_resources = meta.get("epub_resources")
    if not isinstance(raw_resources, list):
        return []
    resources: list[tuple[int, str]] = []
    seen: set[str] = set()
    for fallback_index, raw_resource in enumerate(raw_resources):
        if not isinstance(raw_resource, dict):
            continue
        href = raw_resource.get("href")
        if not isinstance(href, str) or not href or href in seen:
            continue
        raw_index = raw_resource.get("index")
        resource_index = raw_index if isinstance(raw_index, int) else fallback_index
        resources.append((resource_index, href))
        seen.add(href)
    return resources


def _segments_by_resource(chapters: list[Chapter]) -> dict[str, list[Segment]]:
    """按源文顺序聚合逻辑章节中的 EPUB Segment 到物理资源。"""
    grouped: dict[str, list[Segment]] = {}
    for chapter in chapters:
        for segment in chapter.segments:
            href = segment.resource_href
            if href:
                grouped.setdefault(href, []).append(segment)
    return grouped


def _render_epub_resources(
    zin: zipfile.ZipFile,
    chapters: list[Chapter],
    meta: dict[str, object],
    *,
    book_title: str,
    bilingual: bool,
    order: str,
    preserve_source_style: bool,
    source_lang: str,
    editor_note_kinds: frozenset[str] = frozenset(),
) -> dict[str, str]:
    """从原 EPUB 重建稳定模板，并将每个物理 XHTML 仅渲染一次。

    解析状态只保存 Segment 和 ``resource_href``，原始 EPUB 仍是排版与内联
    元素的权威来源。重新执行确定性的锚点标注，比把整份 XHTML 模板复制到
    每个逻辑章节更节省状态空间，也避免同一物理文件被多章分别写回而覆盖。
    """
    resources = _epub_resource_specs(meta)
    grouped = _segments_by_resource(chapters)
    if not resources or not grouped:
        return {}
    declared_hrefs = {href for _index, href in resources}
    undeclared = sorted(set(grouped) - declared_hrefs)
    if undeclared:
        raise ValueError("EPUB 翻译状态引用了未登记的正文资源：" + ", ".join(undeclared[:3]))

    # 延迟导入避免 reader -> models / writer 模块加载期间形成不必要的依赖环。
    from ..ingest.epub_reader import _fragment_anchor_map, annotate_epub_resource

    names = set(zin.namelist())
    raw_toc_paths = meta.get("toc_paths")
    toc_paths = (
        {path for path in raw_toc_paths if isinstance(path, str)}
        if isinstance(raw_toc_paths, list)
        else set()
    )
    prepared: dict[
        str,
        tuple[list[Segment], str, dict[str, dict[str, object]]],
    ] = {}
    for resource_index, href in resources:
        segments = grouped.get(href)
        if not segments:
            continue
        if href not in names:
            raise ValueError(f"EPUB 正文资源不存在：{href}")
        source_data = zin.read(href)
        html = UnicodeDammit(source_data).unicode_markup
        if html is None:
            html = source_data.decode("utf-8", errors="replace")
        _title, annotated_segments, template = annotate_epub_resource(
            html,
            resource_index,
            href,
            book_title=book_title,
            skip_navigation=href in toc_paths,
        )

        # 状态和源书不匹配时不能静默漏回填；这种情况通常表示用户替换了原书。
        available_anchors = {segment.anchor for segment in annotated_segments if segment.anchor}
        required_anchors = {
            segment.anchor for segment in segments if segment.anchor and not segment.cont
        }
        missing = sorted(required_anchors - available_anchors)
        if missing:
            preview = ", ".join(missing[:3])
            raise ValueError(f"EPUB 正文与翻译状态不匹配：{href} 缺少回填锚点 {preview}")

        fresh_by_anchor = {
            segment.anchor: segment for segment in annotated_segments if segment.anchor
        }
        stored_sources: dict[str, str] = {}
        current_anchor: str | None = None
        for segment in segments:
            if segment.cont and current_anchor is not None:
                stored_sources[current_anchor] += segment.source
            elif segment.anchor:
                current_anchor = segment.anchor
                stored_sources[current_anchor] = segment.source
            else:
                current_anchor = None
        changed_anchors = [
            anchor
            for anchor, source in stored_sources.items()
            if fresh_by_anchor[anchor].source != source
        ]
        if changed_anchors:
            preview = ", ".join(changed_anchors[:3])
            raise ValueError(f"EPUB 原文与翻译状态不匹配：{href} 内容已变化（{preview}）")
        fresh_meta_by_anchor = {anchor: segment.meta for anchor, segment in fresh_by_anchor.items()}
        prepared[href] = (segments, template, fresh_meta_by_anchor)

    source_ids_by_resource: dict[str, dict[str, str]] = {}
    source_link_targets: dict[tuple[str, str], str] = {}
    if bilingual:
        for href, (segments, template, _fresh_meta) in prepared.items():
            template_soup = BeautifulSoup(template, "html.parser")
            occupied_ids, tn_id_index = _index_soup_ids(template_soup)
            by_anchor, src_by_anchor, kind_by_anchor, _stored_meta = _segment_render_maps(segments)
            source_ids = _build_source_anchor_ids(
                by_anchor,
                src_by_anchor,
                kind_by_anchor,
                tn_id_index,
                occupied_ids,
            )
            source_ids_by_resource[href] = source_ids
            for fragment, segment_anchor in _fragment_anchor_map(template).items():
                if not isinstance(segment_anchor, str):
                    continue
                source_id = source_ids.get(segment_anchor)
                if fragment and source_id:
                    source_link_targets[(href, fragment)] = source_id

    rendered: dict[str, str] = {}
    for _resource_index, href in resources:
        resource = prepared.get(href)
        if resource is None:
            continue
        segments, template, fresh_meta_by_anchor = resource
        # 编者注记卡片：按物理资源为单位、按锚点插在该段之后。空集 → 不产生任何
        # 卡片串，输出与关闭注记层前逐位元组相同。
        note_cards_by_anchor: dict[str, str] | None = None
        if editor_note_kinds:
            candidate = epub_note_cards_by_anchor(segments, editor_note_kinds)
            note_cards_by_anchor = candidate or None
        rendered[href] = _render_segments_html(
            template,
            segments,
            render_meta_by_anchor=fresh_meta_by_anchor,
            bilingual=bilingual,
            order=order,
            preserve_source_style=preserve_source_style,
            source_lang=source_lang,
            resource_href=href,
            source_ids_by_anchor=source_ids_by_resource.get(href),
            source_link_targets=source_link_targets,
            note_cards_by_anchor=note_cards_by_anchor,
            strip_indent=True,
        )
    return rendered


# ── EPUB 回填入口 ─────────────────────────────────────────────────────────────────
def _assemble_epub(
    store: RunStore,
    source_path: str,
    out_path: str,
    *,
    bilingual: bool = False,
    order: str = "target_first",
    preserve_source_style: bool = False,
    editor_note_kinds: frozenset[str] = frozenset(),
) -> str:
    """复制原 EPUB，并按物理资源替换正文、精确回填目录及目标语言元数据。

    ``editor_note_kinds`` 为空集时不产生任何注记标记/脚注区（输出与关闭注记层前
    逐位元组相同）。
    """
    m = store.load_manifest()
    target_lang_code = _manifest_target_lang(m)
    target_lang = _epub_lang(target_lang_code)
    raw_source_lang = m.get("source_lang", "")
    source_lang = raw_source_lang if isinstance(raw_source_lang, str) else ""
    raw_meta = m.get("meta")
    meta = raw_meta if isinstance(raw_meta, dict) else {}
    raw_toc_entries = meta.get("toc_entries", [])
    toc_entries: list[dict[str, object]] = (
        [entry for entry in raw_toc_entries if isinstance(entry, dict)]
        if isinstance(raw_toc_entries, list)
        else []
    )
    raw_toc_paths = meta.get("toc_paths")
    toc_paths: set[str] = set()
    if isinstance(raw_toc_paths, list):
        toc_paths.update(path for path in raw_toc_paths if isinstance(path, str) and path)
    for entry in toc_entries:
        toc_path = entry.get("toc_path")
        if isinstance(toc_path, str) and toc_path:
            toc_paths.add(toc_path)
    ncx_paths = {
        str(entry["toc_path"])
        for entry in toc_entries
        if entry.get("kind") == "ncx" and isinstance(entry.get("toc_path"), str)
    }

    chapters = [store.load_chapter(c["index"]) for c in m["chapters"]]

    source_title = m.get("title", "") if isinstance(m.get("title"), str) else ""
    book_title = _export_book_title(
        source_title,
        target_lang_code,
        bilingual=bilingual,
    )

    with zipfile.ZipFile(source_path, "r") as zin:
        force_horizontal = _epub_looks_vertical(zin)
        rendered = _render_epub_resources(
            zin,
            chapters,
            meta,
            # 回填标注仍用原书名，避免把导出版后缀误判成正文标题。
            book_title=source_title,
            bilingual=bilingual,
            order=order,
            preserve_source_style=preserve_source_style,
            source_lang=source_lang,
            editor_note_kinds=editor_note_kinds,
        )

        infos = zin.infolist()
        with zipfile.ZipFile(out_path, "w") as zout:
            for info in infos:
                name = info.filename
                low = name.lower()
                data = zin.read(name)
                if name == "mimetype":
                    zout.writestr(info, data, zipfile.ZIP_STORED)
                elif low.endswith(".opf"):
                    zout.writestr(
                        info,
                        _rewrite_opf_metadata(
                            data,
                            book_title=book_title,
                            lang=target_lang,
                            force_horizontal=force_horizontal,
                        ),
                    )
                elif low.endswith(".ncx") or name in ncx_paths:
                    zout.writestr(
                        info,
                        _rewrite_toc(
                            data,
                            toc_entries,
                            is_ncx=True,
                            toc_path=name,
                        ),
                    )
                elif low.endswith(_HTML_EXTS):
                    html_data = rendered[name].encode("utf-8") if name in rendered else data
                    if name in toc_paths or _is_nav(html_data):
                        html_data = _rewrite_toc(
                            html_data,
                            toc_entries,
                            is_ncx=False,
                            toc_path=name,
                        )
                    zout.writestr(
                        info,
                        _rewrite_html_document(
                            html_data,
                            lang=target_lang,
                            force_horizontal=force_horizontal,
                            bilingual=bilingual and not preserve_source_style,
                            # 只有這次實際重新渲染過的章節檔才套用排版基線；
                            # 導覽頁／版權頁／關於頁維持原樣。
                            narration=name in rendered,
                        ),
                    )
                else:
                    zout.writestr(info, data)
    return out_path


def _is_nav(data: bytes) -> bool:
    """粗略判断 HTML 资源是否包含 EPUB3 目录导航。"""
    return b"epub:type" in data and b"toc" in data


def _inject_chapter_styles(
    out_path: str,
    chapter_filenames: set[str],
    lang: str,
    *,
    bilingual: bool,
    narration: bool = False,
) -> None:
    """對寫好的 zip 做一次後處理，把樣式補回各章節 head。

    ``narration`` 預設 **False**（fail-safe）：漏傳只會少注入排版基線，不會靜默
    改寫呼叫端沒打算碰的檔案。EPUB 兩條重建路徑都必須顯式傳 True。

    ebooklib 寫盤時會按模板重建每章 ``<head>``，寫進 ``item.content`` 的內聯
    ``<style>`` 會被丟掉；唯一可靠的補法是事後重寫 zip（複用
    `_rewrite_html_document`，其注入以 ``id`` 判重，故與 ``item.content`` 內已
    存在的樣式並存不會重複）。

    ``narration=True`` 會一併補上地の文首行縮排基線；``bilingual`` 控制雙語原文
    淡化樣式。兩者皆為關時本函式等同純複製。
    """
    with zipfile.ZipFile(out_path, "r") as zin:
        infos = zin.infolist()
        entries = {info.filename: zin.read(info.filename) for info in infos}
    tmp_path = out_path + ".tmp"
    try:
        with zipfile.ZipFile(tmp_path, "w") as zout:
            for info in infos:
                data = entries[info.filename]
                if os.path.basename(info.filename) in chapter_filenames:
                    data = _rewrite_html_document(
                        data,
                        lang=lang,
                        force_horizontal=False,
                        bilingual=bilingual,
                        narration=narration,
                    )
                zout.writestr(info, data)
        os.replace(tmp_path, out_path)
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)


def _build_epub_from_chapters(
    store: RunStore,
    source_path: str,
    out_path: str,
    *,
    bilingual: bool = False,
    order: str = "target_first",
    preserve_source_style: bool = False,
    editor_note_kinds: frozenset[str] = frozenset(),
) -> str:
    """从章节数据生成规范 EPUB3，供无原始 EPUB 模板的输入格式使用。

    ``editor_note_kinds`` 非空时按段落追加编者注记的段尾脚注标记，并在章末追加
    ``<aside>`` 脚注区；为空集时输出与关闭注记层前逐位元组相同。
    """
    from ebooklib import epub

    m = store.load_manifest()
    target_lang_code = _manifest_target_lang(m)
    title = _export_book_title(
        m.get("title", "translated") if isinstance(m.get("title"), str) else "translated",
        target_lang_code,
        bilingual=bilingual,
    )
    lang = _epub_lang(target_lang_code)

    book = epub.EpubBook()
    book.set_identifier(f"trans-novel-{title}")
    book.set_title(title)
    book.set_language(lang)

    spine: list = ["nav"]
    toc: list = []
    chapter_filenames: set[str] = set()
    image_hrefs: dict[str, str] = {}
    raw_meta = m.get("meta")
    manifest_meta = raw_meta if isinstance(raw_meta, dict) else {}
    if m.get("fmt") == "fb2":
        binaries = read_fb2_binaries(source_path)
        cover_id = manifest_meta.get("fb2_cover_image")
        used_hrefs: set[str] = set()
        for index, (resource_id, (content_type, payload)) in enumerate(binaries.items()):
            stem, extension = os.path.splitext(os.path.basename(resource_id))
            safe_stem = _sanitize_filename(stem, f"image-{index}")
            extension = extension.lower() or _IMAGE_EXTENSION_BY_TYPE.get(content_type, ".bin")
            href = f"images/{safe_stem}{extension}"
            suffix = 2
            while href in used_hrefs:
                href = f"images/{safe_stem}-{suffix}{extension}"
                suffix += 1
            used_hrefs.add(href)
            image_hrefs[resource_id] = href
            if resource_id == cover_id:
                book.set_cover(href, payload, create_page=True)
            else:
                book.add_item(
                    epub.EpubItem(
                        uid=f"fb2-image-{index}",
                        file_name=href,
                        media_type=content_type,
                        content=payload,
                    )
                )

    for c in m["chapters"]:
        ch = store.load_chapter(c["index"])
        ch_title = _ch_title(c) or ch.title
        body_parts = []
        images_by_position: dict[int, list[str]] = {}
        raw_images = ch.meta.get("fb2_images")
        if isinstance(raw_images, list):
            for image in raw_images:
                if not isinstance(image, dict):
                    continue
                position = image.get("position")
                resource_id = image.get("id")
                if not isinstance(position, int) or not isinstance(resource_id, str):
                    continue
                href = image_hrefs.get(resource_id)
                if href:
                    images_by_position.setdefault(position, []).append(href)

        paragraphs = _merged_paragraphs(ch)
        note_cards: list[str] = []
        if editor_note_kinds:
            note_cards = chapter_note_cards(ch, editor_note_kinds)
        bubbles = chapter_paragraph_bubbles(ch)
        # 三份清單同源 `_paragraph_segment_groups`；長度不一致代表切分規則被改過一側，
        # 靜默漏泡泡/漏卡片比 abort 更難發現（review 2026-11-01）。
        if len(bubbles) != len(paragraphs) or (
            note_cards and len(note_cards) != len(paragraphs)
        ):
            raise RuntimeError(
                f"paragraph/bubble/note 對位失敗：paragraphs={len(paragraphs)} "
                f"bubbles={len(bubbles)} note_cards={len(note_cards)}"
            )
        # 泡泡分組：`bubble_groups` 給出「相鄰且同說話人」的合併組。有注記卡片的
        # 段落**可以**是最後一個組員（卡片會緊貼整個泡泡之後），但組必須在它之後
        # 關閉——否則卡片會被後面的台詞推走（模板回填路徑的 DOM 相鄰規則同此）。
        group_of: dict[int, int] = {}
        group_speaker: dict[int, str] = {}
        for index, (speaker, members) in enumerate(bubble_groups(bubbles)):
            for position in members:
                group_of[position] = index
                group_speaker[index] = speaker
        open_group: int | None = None
        group_blocks: list[str] = []

        def _flush_group() -> None:
            if open_group is None:
                return
            body_parts.append(dialog_fieldset(group_speaker[open_group], group_blocks))

        for position, (kind, target, source) in enumerate(paragraphs):
            images = [
                f'<div class="fb2-image"><img src="{escape(href, quote=True)}" alt=""/></div>'
                for href in images_by_position.get(position, [])
            ]
            cards = note_cards[position] if note_cards and position < len(note_cards) else ""
            current = group_of.get(position)
            # 圖片與換組都會打斷泡泡：先把上一個泡泡收掉，輸出順序才不會顛倒。
            if images or current != open_group:
                _flush_group()
                group_blocks = []
                open_group = None
            body_parts.extend(images)
            if not images:
                open_group = current
            blocks = _render_paragraph_html(
                kind,
                target,
                source,
                bilingual=bilingual,
                order=order,
                preserve_source_style=preserve_source_style,
            )
            if open_group is None:
                body_parts.extend(blocks)
            else:
                group_blocks.extend(blocks)
            if cards:
                # 屏障段落：先把目前的泡泡收掉，卡片才能緊貼這一段。
                _flush_group()
                group_blocks = []
                open_group = None
                body_parts.append(cards)
        _flush_group()
        body_parts.extend(
            f'<div class="fb2-image"><img src="{escape(href, quote=True)}" alt=""/></div>'
            for href in images_by_position.get(len(paragraphs), [])
        )
        fname = f"ch{c['index']}.xhtml"
        chapter_filenames.add(fname)
        item = epub.EpubHtml(title=ch_title, file_name=fname, lang=lang)
        item.content = (
            f'<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="{lang}">'
            f"<head><title>{escape(ch_title)}</title></head>"
            f"<body>{''.join(body_parts)}</body></html>"
        )
        book.add_item(item)
        spine.append(item)
        toc.append(item)

    book.toc = toc
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    book.spine = spine
    epub.write_epub(out_path, book)
    _inject_chapter_styles(
        out_path,
        chapter_filenames,
        lang,
        bilingual=bilingual and not preserve_source_style,
        narration=True,
    )
    return out_path


def _build_epub_from_html_templates(
    store: RunStore,
    source_path: str,
    out_path: str,
    *,
    bilingual: bool = False,
    order: str = "target_first",
    preserve_source_style: bool = False,
    editor_note_kinds: frozenset[str] = frozenset(),
) -> str:
    """Build EPUB from rendered HTML templates and package their media resources.

    ``editor_note_kinds`` 非空时按 Segment 锚点追加编者注记的段尾脚注标记，并在
    章末追加 ``<aside>`` 脚注区；为空集时输出与关闭注记层前逐位元组相同。
    """
    from ebooklib import epub

    manifest = store.load_manifest()
    raw_target_lang = manifest.get("target_lang", "zh")
    target_lang_code = raw_target_lang if isinstance(raw_target_lang, str) else "zh"
    raw_title = manifest.get("title", "translated")
    title = _export_book_title(
        raw_title if isinstance(raw_title, str) else "translated",
        target_lang_code,
        bilingual=bilingual,
    )
    lang = _epub_lang(target_lang_code)
    raw_meta = manifest.get("meta")
    meta = raw_meta if isinstance(raw_meta, dict) else {}
    head_html = meta.get("head_html", "")
    head_html = head_html if isinstance(head_html, str) else ""
    resource_source = _template_resource_source(store, manifest, source_path)

    book = epub.EpubBook()
    book.set_identifier(f"trans-novel-{title}")
    book.set_title(title)
    book.set_language(lang)
    spine: list = ["nav"]
    toc: list = []
    packaged_assets: dict[str, tuple[str, bytes]] = {}
    chapter_filenames: set[str] = set()

    for chapter_meta in manifest["chapters"]:
        chapter = store.load_chapter(chapter_meta["index"])
        chapter_title = _ch_title(chapter_meta) or chapter.title
        note_cards_by_anchor: dict[str, str] | None = None
        if editor_note_kinds:
            candidate = epub_note_cards_by_anchor(chapter.segments, editor_note_kinds)
            note_cards_by_anchor = candidate or None
        rendered = _render_chapter_html(
            chapter,
            bilingual=bilingual,
            order=order,
            preserve_source_style=preserve_source_style,
            note_cards_by_anchor=note_cards_by_anchor,
            strip_indent=True,
        )
        rendered, assets = _package_html_resources(
            rendered,
            source_dir=os.path.dirname(os.path.abspath(resource_source)),
            href_prefix="assets",
        )
        packaged_assets.update(assets)
        filename = f"ch{chapter.index}.xhtml"
        chapter_filenames.add(filename)
        item = epub.EpubHtml(title=chapter_title, file_name=filename, lang=lang)
        item.content = (
            f'<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="{lang}">'
            f"<head><title>{escape(chapter_title)}</title>{head_html}</head>"
            f"<body>{rendered}</body></html>"
        )
        book.add_item(item)
        spine.append(item)
        toc.append(item)

    for index, (href, (media_type, payload)) in enumerate(packaged_assets.items()):
        book.add_item(
            epub.EpubItem(
                uid=f"html-resource-{index}",
                file_name=href,
                media_type=media_type,
                content=payload,
            )
        )
    book.toc = toc
    book.spine = spine
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    epub.write_epub(out_path, book)
    _inject_chapter_styles(
        out_path,
        chapter_filenames,
        lang,
        bilingual=bilingual and not preserve_source_style,
        narration=True,
    )
    return out_path
