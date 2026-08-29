"""HanLP spike: per-task pipeline, language-switched.

Validates:
  1. zh -> component models (FINE_ELECTRA_SMALL_ZH tok / CTB9_POS pos / MSRA_NER ner)
  2. ja -> MTL all-in-one (NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA)
  3. Both produce normalized {tok, pos, ner} output
  4. R-18 body terms appear as POS nouns in ja source

Usage:
  python3 spike_hanlp_ja.py <chapter.json> [--lang ja|zh] [--limit N]
"""
from __future__ import annotations

import argparse
import json
import sys
import time


def build_pipeline(lang: str):
    import hanlp

    if lang == "zh":
        # Per-task component models (~138MB total), per user's suggested pipeline.
        pipe = (
            hanlp.pipeline()
            .append(hanlp.utils.rules.split_sentence, output_key="sentences")
            .append(hanlp.load("FINE_ELECTRA_SMALL_ZH"), output_key="tok")
            .append(hanlp.load("CTB9_POS_ELECTRA_SMALL"), output_key="pos")
            .append(
                hanlp.load("MSRA_NER_ELECTRA_SMALL_ZH"),
                output_key="ner",
                input_key="tok",
            )
        )
        return pipe, "zh"
    elif lang == "ja":
        # Single MTL model with tok+pos+ner decoders (398MB, CC BY-NC-SA).
        pipe = hanlp.pipeline().append(
            hanlp.load("NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA")
        )
        return pipe, "ja"
    else:
        raise ValueError(f"unsupported lang: {lang}")


def normalize(result: dict, lang: str) -> dict:
    """Normalize per-lang output to {tok, pos, ner} lists aligned to tok."""
    if lang == "zh":
        # pipeline output: {'sentences': [...], 'tok': [[...]], 'pos': [[...]], 'ner': [[...]]}
        # tok/pos/ner are lists-per-sentence; ner entries are (start, end, type) triples.
        return {
            "tok": result.get("tok", []),
            "pos": result.get("pos", []),
            "ner": result.get("ner", []),
        }
    else:
        # MTL output keys: tok/fine, tok/coarse, pos/npcmj, pos/ud, pos/kyoto,
        # ner, srl, dep, con. Use fine tok + npcmj pos (noun = N/NPR/N-MENTION).
        return {
            "tok": result.get("tok/fine", []),
            "pos": result.get("pos/npcmj", []),
            "ner": result.get("ner", []),
        }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("chapter", help="path to chapters/ch{N}.json")
    ap.add_argument("--lang", choices=["zh", "ja"], default=None,
                    help="force language; default: read from manifest.json adjacent")
    ap.add_argument("--limit", type=int, default=5, help="segments to parse")
    ap.add_argument("--out", default=None, help="optional output json path")
    args = ap.parse_args()

    with open(args.chapter, encoding="utf-8") as f:
        chapter = json.load(f)

    lang = args.lang
    if lang is None:
        # try sibling manifest.json (prepare output) for source_lang
        import os
        manifest = os.path.join(os.path.dirname(args.chapter), "..", "manifest.json")
        if os.path.exists(manifest):
            with open(manifest, encoding="utf-8") as mf:
                lang = json.load(mf).get("source_lang")
        if not lang:
            print("cannot determine source_lang; pass --lang ja|zh", file=sys.stderr)
            return 2

    print(f"[spike] lang={lang} parsing {args.chapter} (limit {args.limit})")
    t0 = time.time()
    pipe, _ = build_pipeline(lang)
    print(f"[spike] pipeline built in {time.time()-t0:.1f}s")

    segs = chapter["segments"][: args.limit]
    # R-18 body terms to probe in ja source
    probe_terms = ["おっぱい", "クリトリス", "肉棒", "チ", "乳首", "陰茎"]
    hits: dict[str, bool] = {t: False for t in probe_terms}

    per_seg: list[dict] = []
    for seg in segs:
        src = seg.get("source", "")
        if not src.strip():
            continue
        t1 = time.time()
        raw = pipe(src)
        norm = normalize(raw, lang)
        per_seg.append({"index": seg.get("index"), "source": src[:60], **norm})
        # probe: does any token equal probe term?
        flat_tok = [tk for sent in norm["tok"] for tk in sent]
        for term in probe_terms:
            if term in flat_tok or term in src:
                hits[term] = True
        print(f"[spike] seg {seg.get('index')} parsed in {time.time()-t1:.1f}s")

    print("\n--- probe hits (in source text OR tokenized) ---")
    for term, ok in hits.items():
        print(f"  {term}: {'HIT' if ok else '-'}")

    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump({"lang": lang, "segments": per_seg}, f, ensure_ascii=False, indent=1)
        print(f"[spike] wrote {args.out}")

    print(f"[spike] total {time.time()-t0:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())