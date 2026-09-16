"""Ruby 重驗探針：不連網、不呼叫 LLM、不寫入正式狀態。"""

from __future__ import annotations

import os
import tempfile

from trans_novel.agents.analyzer import _clean_field
from trans_novel.glossary.store import GlossaryStore, GlossaryTerm
from trans_novel.ingest.epub_reader import (
    annotate_epub_resource,
    ruby_clean_to_bearing,
    strip_ruby_markers,
)
from trans_novel.ingest.models import Chapter, Segment
from trans_novel.ingest.segmenter import split_long_segments


def source(html: str) -> str:
    _title, segments, _template = annotate_epub_resource(html, 0, "chapter.xhtml")
    return segments[0].source


def main() -> None:
    dom_a = "<html><body><p>A<ruby>梅<rt>うめ</rt></ruby></p></body></html>"
    dom_b = "<html><body><p><ruby>A梅<rt>うめ</rt></ruby></p></body></html>"
    print("dom_collision", source(dom_a), source(dom_b), source(dom_a) == source(dom_b))

    marked = "梅〘うめ〙屋敷櫻子〘こ〙"
    clean = strip_ruby_markers(marked)
    bounds = [ruby_clean_to_bearing(marked, n) for n in (0, 1, len(clean))]
    print("partial", clean, bounds, marked[bounds[0] : bounds[-1]])
    print("multi_rt", source("<html><body><p><ruby>山田<rt>やま</rt><rt>だ</rt></ruby></p></body></html>"))
    duplicate = "梅〘うめ〙と梅〘ばい〙"
    first = strip_ruby_markers(duplicate).find("梅")
    first_bounds = (
        ruby_clean_to_bearing(duplicate, first),
        ruby_clean_to_bearing(duplicate, first + len("梅")),
    )
    print("first_find", duplicate, first, first_bounds, duplicate[first_bounds[0] : first_bounds[1]])
    print("clean_bool", repr(_clean_field(True)), repr(_clean_field(False)))

    chapter = Chapter(
        index=0,
        segments=[
            Segment(
                index=7,
                source="甲。乙。",
                anchor="tn0_7",
                resource_href="OEBPS/ch.xhtml",
                meta={"epub_annotations": {"version": 1, "items": []}},
            )
        ],
    )
    split_long_segments([chapter], 2)
    print(
        "split_meta",
        [(s.index, s.source, s.cont, s.anchor, sorted(s.meta)) for s in chapter.segments],
    )

    with tempfile.TemporaryDirectory() as temp_dir:
        store = GlossaryStore(os.path.join(temp_dir, "probe.db"))
        try:
            store.upsert_term(GlossaryTerm(source="梅", target="梅", reading="old"), chapter=0)
            result = store.upsert_term(GlossaryTerm(source="梅", target="梅", reading="new"), chapter=1)
            term = store.get_term("梅")
            assert term is not None
            print("upsert_nonempty", result, term.reading)
            store.upsert_term(GlossaryTerm(source="梅", target="梅", reading=""), chapter=2)
            term = store.get_term("梅")
            assert term is not None
            print("upsert_empty", term.reading)
            store.upsert_term(
                GlossaryTerm(source="桜", target="櫻", reading="old", status="provisional"), chapter=0
            )
            store.upsert_term(
                GlossaryTerm(source="桜", target="櫻", reading="", status="ok"),
                chapter=1,
                replace_provisional=True,
            )
            term = store.get_term("桜")
            assert term is not None
            print("final_provisional_empty", term.reading)
        finally:
            store.close()


if __name__ == "__main__":
    main()
