"""Generic association-rule mining core (language-agnostic, stdlib only).

Exception to the Chinese-docstring convention: this module must contain
zero CJK characters so a grep assertion can lock the adapter boundary
(``trans_novel/agents/voice_classifier.py`` owns NFKC / n-gram / positional
logic). All docstrings/comments here are English on purpose.

First principles:
- A transaction is one observation unit with a stable anchor
  (``ch:seg`` for itemsets, ``ch:seg#span:sent`` derived anchors collapsed
  back to ``ch:seg`` for sequences).
- Support counts DISTINCT anchors, never in-transaction occurrences.
  Repeating a cue 68 times in one segment still contributes exactly 1.
- Closed/maximal pruning removes redundant outputs that share the same
  supporting anchor set: subsumed strings (substring with equal anchors)
  and subsumed sequences are not emitted.

Used by ``voice_classifier`` (Japanese adapter). No Japanese literals,
no NFKC, no n-gram generation in this file.
"""

from __future__ import annotations

from dataclasses import dataclass, field

__all__ = [
    "Transaction",
    "SequenceTransaction",
    "mine_frequent_singletons",
    "prune_subsumed_strings",
    "mine_frequent_sequences",
]


@dataclass(frozen=True)
class Transaction:
    """One unordered observation: distinct items seen in one anchor unit."""

    items: frozenset[str]
    anchor: str


@dataclass(frozen=True)
class SequenceTransaction:
    """One ordered observation: cue sequence within a single boundary unit.

    Boundary unit for voice rules is one (span, sentence) group; the
    ``anchor`` stays the ``ch:seg`` address so support counts distinct
    segments even when one segment yields several boundary units.
    """

    sequence: tuple[str, ...]
    anchor: str
    speaker: str = ""
    items: frozenset[str] = field(default_factory=frozenset)


def mine_frequent_singletons(
    transactions: list[Transaction],
    min_support_count: int,
) -> dict[str, set[str]]:
    """Map each item to its distinct-anchor set, keeping only frequent ones.

    ``min_support_count`` counts distinct anchors (>= 1). Items below the
    threshold are dropped. Deterministic: anchor sets are ``set``; callers
    sort on output.
    """
    anchors: dict[str, set[str]] = {}
    for tx in transactions:
        for item in tx.items:
            anchors.setdefault(item, set()).add(tx.anchor)
    return {
        item: set(support)
        for item, support in anchors.items()
        if len(support) >= min_support_count
    }


def prune_subsumed_strings(
    item_to_anchors: dict[str, set[str]],
) -> dict[str, set[str]]:
    """Drop a string subsumed by a longer string with the same anchor set.

    ``short`` is pruned iff there exists ``long`` such that ``short != long``,
    ``short`` is a substring of ``long``, and both share exactly the same
    supporting anchors. This collapses spelling-variant families
    (e.g. repeated-character expansions that always co-occur in the same
    segments) to their maximal form without any language knowledge.
    """
    items = list(item_to_anchors.keys())
    drop: set[str] = set()
    for short in items:
        support = item_to_anchors[short]
        for long in items:
            if long == short or len(long) <= len(short):
                continue
            if short in long and item_to_anchors[long] == support:
                drop.add(short)
                break
    return {item: set(s) for item, s in item_to_anchors.items() if item not in drop}


def _is_subsequence(pattern: tuple[str, ...], sequence: tuple[str, ...]) -> bool:
    """Order-preserving (not necessarily contiguous) subsequence check."""
    if not pattern:
        return False
    pos = 0
    for token in sequence:
        if token == pattern[pos]:
            pos += 1
            if pos == len(pattern):
                return True
    return False


def mine_frequent_sequences(
    transactions: list[SequenceTransaction],
    min_support_count: int,
    max_len: int = 3,
) -> dict[tuple[str, ...], set[str]]:
    """Mine frequent ordered patterns with distinct-anchor support.

    Candidate patterns are subsequences of observed sequences (order kept,
    contiguity not required, matching the legacy ``ordered_pairs`` semantics
    of ``a before b`` within one boundary unit). A pattern is frequent iff
    at least ``min_support_count`` distinct anchors contain it. Subsumed
    patterns (a shorter pattern whose anchor set equals a longer pattern
    that contains it as subsequence) are pruned, keeping maximal forms.

    Naive enumeration is fine: the corpus is small (low-thousands of
    transactions) and ``max_len`` defaults to 3. No external dependencies.
    """
    if min_support_count < 1:
        min_support_count = 1
    if max_len < 2:
        max_len = 2
    # Distinct candidate patterns up to max_len from observed sequences.
    candidates: set[tuple[str, ...]] = set()
    for tx in transactions:
        seq = tx.sequence
        n = len(seq)
        for length in range(2, min(max_len, n) + 1):
            # Ordered index combinations (subsequence, not substring).
            stack: list[tuple[int, tuple[str, ...]]] = [(0, ())]
            while stack:
                start, prefix = stack.pop()
                if len(prefix) == length:
                    candidates.add(prefix)
                    continue
                for i in range(start, n):
                    if n - i < length - len(prefix):
                        break
                    stack.append((i + 1, prefix + (seq[i],)))
    # Distinct-anchor support per candidate.
    support: dict[tuple[str, ...], set[str]] = {}
    for pattern in candidates:
        anchors = {
            tx.anchor for tx in transactions if _is_subsequence(pattern, tx.sequence)
        }
        if len(anchors) >= min_support_count:
            support[pattern] = anchors
    # Prune patterns subsumed by a longer frequent pattern with equal anchors.
    drop: set[tuple[str, ...]] = set()
    patterns = list(support.keys())
    for short in patterns:
        for long in patterns:
            if len(long) <= len(short) or support[long] != support[short]:
                continue
            if _is_subsequence(short, long):
                drop.add(short)
                break
    return {p: set(s) for p, s in support.items() if p not in drop}
