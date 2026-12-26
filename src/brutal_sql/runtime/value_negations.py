"""Which negation governs a value's comparison, so the question is refused
(ANT-126).

A negation that governs a comparison from further back makes it unclear:
"not after March 2024", "orders that are not in any way over 7", "orders
that never had a total amount of at least 7". So does one before a value
with no comparison words: "orders not in January 2026" is no filter "in
January". Such a value is never bound,
and the question is refused rather than answered with the opposite rows.

A negation of a table is an anti-join phrase instead: "orders with no
complaints after January 2026", "products never ordered priced more than
2". So a negation governs a comparison only when no table word of the graph
comes between the two. A table word is any word of a table's name,
singular or plural ("complaint", "complaints", "order", "items"), or one
with "ed" ("ordered"), or a verb of VERB_TABLE_WORDS ("complained",
ANT-127). The words come from the graph's tables; derived and
mirror nodes do not count. Without a graph there are no table words, and
every negation further back governs.

Words that start with the negation ("not over 7", "no more than 7") are
the comparison's own and stay clear, and the ANT-123 rule for a negation a
word or two before a bare word (value_comparisons.has_unclear_negation) is
unchanged.
"""

import re

from brutal_sql.graph import Graph
from brutal_sql.runtime.value_comparisons import has_unclear_negation
from brutal_sql.runtime.value_model import Value
from brutal_sql.sentences.roles import readable_name

GOVERNING_NEGATION = re.compile(
    r"(?<!\w)(?:not|never|no|without|\w+n['’]t)(?!\w)", re.IGNORECASE
)
"""A negation that may govern a later comparison; "without" counts as "no"."""
WORD = re.compile(r"[^\W\d_]+")
VERB_ENDINGS = ("ed", "d")
"""Endings that make a table word a verb: "ordered" is "order" + "ed"."""
VERB_TABLE_WORDS = {"complain": "complaint"}
"""Verb stems that stand for a table word they do not spell out (ANT-127):
"complained" is "complaint". Kept explicit, since a general "table word
less one letter" rule turns "produced", "shipped" or "managed" into
product, shipper or manager."""


def is_unclear_comparison(
    question: str, value: Value, graph: Graph | None = None
) -> bool:
    """Return True if a negation makes the value's comparison unclear: one a
    word or two before its bare word (has_unclear_negation), or one before
    its comparison words, or before the value itself when it has none
    ("orders not in January 2026"), that governs them (governs_what_follows,
    with the table words of graph). Such a value must not be bound."""
    if has_unclear_negation(question, value):
        return True
    words = value.comparison_words or value.words
    return governs_what_follows(question[: words.start], table_words(graph))


def governs_what_follows(text: str, tables: frozenset[str] = frozenset()) -> bool:
    """Return True if the last negation in text reaches the end of text: no
    word of tables (see table_words) comes after it.

    "orders with no complaints " gives False when tables holds "complaint";
    "orders that are not in any way " and "orders not placed " give True;
    text with no negation gives False.
    """
    negations = list(GOVERNING_NEGATION.finditer(text))
    if not negations:
        return False
    rest = text[negations[-1].end() :]
    return not any(is_table_word(word, tables) for word in WORD.findall(rest))


def is_table_word(word: str, tables: frozenset[str]) -> bool:
    """Return True if word, made singular, or without a verb ending, is one
    of tables: "complaints" and "ordered" are, for "complaint" and "order".
    So is a verb of VERB_TABLE_WORDS ("complained" for "complaint",
    ANT-127; see table_word_of)."""
    return table_word_of(word, tables) is not None


def table_word_of(word: str, tables: frozenset[str]) -> str | None:
    """Return the word of tables that word stands for, or None: "complaints"
    gives "complaint", "ordered" gives "order", "complained" gives
    "complaint" (VERB_TABLE_WORDS). "placed", "priced", "orderly",
    "produced" and "shipped" give None (no such table word)."""
    lowered = word.lower()
    if _singular(lowered) in tables:
        return _singular(lowered)
    for ending in VERB_ENDINGS:
        if not lowered.endswith(ending):
            continue
        stem = lowered[: -len(ending)]
        if stem in tables:
            return stem
        if VERB_TABLE_WORDS.get(stem) in tables:
            return VERB_TABLE_WORDS[stem]
    return None


def table_words(graph: Graph | None) -> frozenset[str]:
    """Return the singular words of the graph's table names: order_items
    gives "order" and "item". Derived and mirror nodes are left out; no
    graph gives no words. Raises TypeError if graph is not a Graph or None.
    """
    if graph is None:
        return frozenset()
    if not isinstance(graph, Graph):
        raise TypeError(f"graph must be a Graph, got {type(graph).__name__}")
    return frozenset(
        _singular(part)
        for node in graph.nodes
        if node.derived_from is None and node.mirror_of is None
        for part in readable_name(node.name).split()
    )


def _singular(word: str) -> str:
    """Return partition_columns.singular(word), imported here because the
    operators package imports this module (through where.py)."""
    from brutal_sql.runtime.operators.partition_columns import singular

    return singular(word)
