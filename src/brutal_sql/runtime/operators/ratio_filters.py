"""Whether a share by a name the mirror fix opened drops a filter (ANT-132).

Before ANT-132 a bare name that a mirror node copies ("name" for
employee.name, copied by managers) was shared, so "share of employees by
name in sales" was refused. Counting mirror copies no more opens that name,
and a share never filters (a candidate with a WHERE gets no ratio), so
"in sales" would be dropped. The guard runs only where the group is named
by such an opened name (opens_by_mirror_fix): every other question is
judged exactly as before.

There a word after "in", "for", "with", "from", ... is a filter the share
would drop, unless it is a table or column name of the graph ("for each
employee"), a label of an enum column, or a ratio word ("in percent").
Articles and "each", "every", "all" between are skipped. "of" is no filter
word: "by name of the employee". Only the question is read; nothing
reaches the SQL.
"""

import re

from brutal_sql.graph import Graph
from brutal_sql.runtime.operators.ratio_group_words import PHRASE_ENDS, group_phrase
from brutal_sql.runtime.operators.ratio_words import graph_names, plural
from brutal_sql.runtime.operators.select_items import OutputItem

FILTER_WORDS = PHRASE_ENDS - {"of", "and", "or"}
"""Connective words that start a filter: "in sales", "for 2026"."""

SKIPPED_WORDS = ("the", "a", "an", "each", "every", "all")
"""Words between a filter word and the word it filters on."""

RATIO_WORDS = frozenset(
    {"percent", "percents", "percentage", "percentages", "share", "shares"}
    | {"ratio", "ratios", "fraction", "fractions", "total", "totals", "whole"}
)
"""Words that say how the share is shown, not what it filters."""

FILTER_PHRASE = re.compile(
    rf"(?<!\w)(?:{'|'.join(sorted(FILTER_WORDS))})\s+"
    rf"(?:(?:{'|'.join(SKIPPED_WORDS)})\s+)*(\w+)",
    re.IGNORECASE,
)


def drops_mirror_opened_filter(graph: Graph, question: str, group: OutputItem) -> bool:
    """Return True if question names the group only by a name the mirror
    fix opened and has a filter the share would drop: "by name in sales"."""
    return opens_by_mirror_fix(graph, question, group) and drops_a_filter(
        graph, question
    )


def opens_by_mirror_fix(graph: Graph, question: str, group: OutputItem) -> bool:
    """Return True if no phrase of question names the group when mirror
    copies count as columns (as before ANT-132): "share of employees by
    name" on a graph with a managers mirror."""
    return group_phrase(graph, question, group, with_copies=True) is None


def drops_a_filter(graph: Graph, question: str) -> bool:
    """Return True if a filter word of question is followed by a word that
    is no graph name, enum label or ratio word: "by name in sales"."""
    known = known_words(graph)
    return any(
        match.group(1).lower() not in known
        for match in FILTER_PHRASE.finditer(question)
    )


def known_words(graph: Graph) -> frozenset[str]:
    """Return the lower-case words of graph's names (singular and plural),
    of its enum labels, and the ratio words."""
    words = {word for name in graph_names(graph) for word in re.split(r"[\s_]+", name)}
    words |= {plural(word) for word in words}
    labels = {
        word
        for node in graph.nodes
        for attribute in node.attributes
        for label in attribute.enum_values
        for word in re.findall(r"\w+", label)
    }
    return frozenset(word.lower() for word in words | labels if word) | RATIO_WORDS
