"""Read the two parts of an "or" question for the UNION operator (M5.13).

"Customers who placed an order or made a complaint" has one "or" hint
(M5.02). The text before it is the first part, the text after it the
second. Each part must name the tables of one candidate's EXISTS
conditions, by the graph's own table names:

    named_tables(graph, "Customers who placed an order") -> {customer, orders}
    named_tables(graph, "made a complaint")              -> {complaints}

Words are compared in singular form and as whole words; a name found inside
a longer name ("order" in "order items") counts only as the longer one.

branch_negation says whether the second part is negated: only a negation
that opens the part and governs its verb counts ("or never made a
complaint", "or did not make a complaint"). A negation anywhere else ("or
made a complaint that was not resolved") qualifies something the candidates
cannot say, so it gives None and the operator refuses.
"""

import re

from brutal_sql.graph import Graph
from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.operators.partition_columns import singular
from brutal_sql.sentences.roles import readable_name

OR = "or"
WORD = re.compile(r"[a-z0-9]+")
NEGATION = re.compile(
    r"(?<!\w)(?:not|no|never|without|none|nor|neither)(?!\w)|n['’]t(?!\w)",
    re.IGNORECASE,
)


def question_parts(hint: Hint, question: str) -> tuple[str, str] | None:
    """Return the question's text before and after the hint's one "or".

    Returns None when the hint has more or fewer than one place, or its
    place is not an "or" of this question.
    """
    if len(hint.words) != 1 or not isinstance(hint.words[0], MatchedWords):
        return None
    start, end = hint.words[0].start, hint.words[0].end
    if not (0 <= start < end <= len(question)):
        return None
    if question[start:end].lower() != OR:
        return None
    return question[:start], question[end:]


GOVERNING_NEGATION = re.compile(
    r"\s*(?:(?:who|that|which)\s+)?"
    r"(?:never|(?:did|does|do|has|have|had)(?:\s+not|n['’]t))(?!\w)",
    re.IGNORECASE,
)
"""A negation of the part's verb at its start: never, did not, hasn't..."""


def branch_negation(text: str) -> bool | None:
    """Return whether the part's verb is negated, or None if unclear.

    "never made a complaint" -> True, "made a complaint" -> False, "made a
    complaint that was not resolved" -> None: a negation that does not open
    the part may qualify anything, so the branch cannot be read.
    """
    governing = GOVERNING_NEGATION.match(text)
    rest = text[governing.end() :] if governing else text
    if is_negated(rest):
        return None
    return governing is not None


def is_negated(text: str) -> bool:
    """Return True if text holds a negation: not, no, never, without, n't..."""
    return NEGATION.search(text) is not None


def named_tables(graph: Graph, text: str) -> frozenset[str]:
    """Return the graph nodes whose names text holds as whole words.

    "placed an order with order items" names orders and order_items; the
    "order" inside "order items" does not count again.
    """
    words = [singular(word) for word in WORD.findall(text.lower())]
    spans = [
        (start, start + len(name), node)
        for node, name in _node_words(graph).items()
        for start in range(len(words) - len(name) + 1)
        if words[start : start + len(name)] == name
    ]
    return frozenset(
        node
        for start, end, node in spans
        if not any(_strictly_inside(start, end, other) for other in spans)
    )


def _node_words(graph: Graph) -> dict[str, list[str]]:
    """Return each node's name as singular words, e.g. order_items -> order item."""
    return {
        node.name: [
            singular(word) for word in WORD.findall(readable_name(node.name).lower())
        ]
        for node in graph.nodes
    }


def _strictly_inside(start: int, end: int, other: tuple[int, int, str]) -> bool:
    """Return True if words[start:end] lies inside the longer span other."""
    other_start, other_end, _ = other
    inside = other_start <= start and end <= other_end
    return inside and (end - start) < (other_end - other_start)
