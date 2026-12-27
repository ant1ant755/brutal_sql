"""The text a question is embedded with: "the most orders" read as a count (ANT-134).

Retrieval and re-scoring compare the question with candidate sentences. A
grouped count says "number of orders" and its ranked version "with the
highest number of orders", so "the customer with the highest number of
orders" finds it while "the customer with the most orders" does not: the
count ranks 11th, below the top-k, and where it is retrieved its version
scores below the plain "customer who placed orders.", which leaves "the
most" unused, so the question was refused.

count_wording returns the question with each "the most", "the fewest" or
"the least" phrase of a the_most / the_least ORDER BY hint written as "the
highest number of" or "the lowest number of", only when the next words
name a table of the graph by all the words of its name ("orders", "order
items", singular or plural), a table is named before the phrase (the
subject whose rows are ranked, counted_subject), no other table word is
in the question, and only for a plain question: every word is
a word of a hint, of a table name, of an edge verb ("placed") or one of
CONNECTIVES. "the customer from UK with the most orders" or "... per
country" keep their words: a filter or a group the count would not hold.
Only the embedded text changes: hints, values and operators still read
the question as asked.
"""

import re
from collections.abc import Sequence

from brutal_sql.graph import Graph
from brutal_sql.runtime.depth_guards import words_of
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operators.order_limit import ORDER_LIMIT
from brutal_sql.runtime.operators.partition_columns import singular
from brutal_sql.runtime.value_negations import is_table_word, table_words
from brutal_sql.sentences.roles import readable_name

COUNT_WORDING = {
    "the most": "the highest number of",
    "the fewest": "the lowest number of",
    "the least": "the lowest number of",
}
"""The ranking phrases read as a count, and how they are written."""
CONNECTIVES = frozenset(
    {"the", "a", "an", "with", "which", "who", "that", "has", "have", "had"}
)
"""Words a plain counted question may hold besides hint, table and verb words."""
NEXT_WORDS = re.compile(r"\s+([a-z]+)(?:\s+([a-z]+))?", re.IGNORECASE)


def count_wording(question: str, hints: Sequence[Hint], graph: Graph) -> str:
    """Return question with each counted "the most <table>" made "the
    highest number of <table>" ("the fewest", "the least": "the lowest
    number of"); question itself when there is none.

    Raises TypeError if question is not a string, hints not a sequence of
    Hint or graph not a Graph.
    """
    _check_input(question, hints, graph)
    for start, end in sorted(_counted_spans(question, hints, graph), reverse=True):
        wording = COUNT_WORDING[question[start:end].lower()]
        question = question[:start] + wording + question[end:]
    return question


def counted_subject(question: str, hints: Sequence[Hint], graph: Graph) -> str | None:
    """Return the table whose rows a counted question ranks, or None.

    It is the first table the question names ("customer" in "which
    customer has the most orders"), when count_wording changes the
    question; None otherwise. Raises TypeError as count_wording does.
    """
    _check_input(question, hints, graph)
    spans = _counted_spans(question, hints, graph)
    if not spans:
        return None
    return _first_table(question[: min(spans)[0]], _table_names(graph))


def _counted_spans(
    question: str, hints: Sequence[Hint], graph: Graph
) -> list[tuple[int, int]]:
    """Return the (start, end) of the phrase count_wording rewrites, [] or
    one: in a plain question with one COUNT_WORDING phrase of an ORDER BY
    hint, a table named before it (the subject), a table's name right after
    it (the counted table) and no other table word anywhere."""
    if not _is_plain(question, hints, graph):
        return []
    spans = {
        (matched.start, matched.end)
        for hint in hints
        if hint.operator == ORDER_LIMIT
        for matched in hint.words
        if matched.text.lower() in COUNT_WORDING
    }
    if len(spans) != 1:
        return []
    ((start, end),) = spans
    names = _table_names(graph)
    subject = _first_table(question[:start], names)
    counted = _table_after(question[end:], names)
    if subject is None or counted is None:
        return []
    named = len(names[subject]) + len(names[counted])
    return [(start, end)] if _table_word_count(question, graph) == named else []


def _table_word_count(question: str, graph: Graph) -> int:
    """Return how many words of the question are table words."""
    tables = table_words(graph)
    return sum(is_table_word(word, tables) for word in words_of(question))


def _is_plain(question: str, hints: Sequence[Hint], graph: Graph) -> bool:
    """Return True if every word of the question is a hint word, a table
    word, a word of an edge verb or one of CONNECTIVES."""
    known = CONNECTIVES | {
        word
        for hint in hints
        for matched in hint.words
        for word in words_of(matched.text)
    }
    known |= {
        word
        for node in graph.nodes
        for edge in node.edges
        for word in words_of(edge.verb_label)
    }
    tables = table_words(graph)
    return all(
        word in known or is_table_word(word, tables) for word in words_of(question)
    )


def _table_after(after: str, names: dict[str, list[str]]) -> str | None:
    """Return the table named by the words right after a phrase, the
    longest name first; None if they name none."""
    found = NEXT_WORDS.match(after)
    if found is None:
        return None
    words = [singular(word) for word in found.groups() if word]
    for table, name in sorted(names.items(), key=lambda item: -len(item[1])):
        if words[: len(name)] == name:
            return table
    return None


def _first_table(text: str, names: dict[str, list[str]]) -> str | None:
    """Return the first table text names by all the words of its name, the
    longest name first ("order items" before "orders")."""
    words = [singular(word) for word in words_of(text)]
    longest_first = sorted(names.items(), key=lambda item: -len(item[1]))
    for start in range(len(words)):
        for table, name in longest_first:
            if words[start : start + len(name)] == name:
                return table
    return None


def _table_names(graph: Graph) -> dict[str, list[str]]:
    """Return the singular words of each real table's name, in order."""
    return {
        node.name: [singular(part) for part in readable_name(node.name).split()]
        for node in graph.nodes
        if node.mirror_of is None and node.derived_from is None
    }


def _check_input(question: object, hints: object, graph: object) -> None:
    """Raise TypeError unless the arguments have the right types."""
    if not isinstance(question, str):
        raise TypeError(f"question must be a string, got {type(question).__name__}")
    if not isinstance(graph, Graph):
        raise TypeError(f"graph must be a Graph, got {type(graph).__name__}")
    if not isinstance(hints, Sequence) or not all(
        isinstance(hint, Hint) for hint in hints
    ):
        raise TypeError("hints must be a sequence of Hint")
