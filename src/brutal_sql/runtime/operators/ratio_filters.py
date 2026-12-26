"""Whether a share question asks for a filter no share can keep (ANT-132).

A share never filters: a candidate with a WHERE gets no ratio, and a WHERE
after the ratio is refused (ratio.py). So a word after "in", "for", "with",
"from", ... ("share of employees by name in sales") is a filter the share
would drop, unless the share accounts for it: a table or column name of the
graph ("by country of the customer", "for each customer"), a label of an
enum column ("in UK", which other checks hold the answer to), or a ratio
word ("in percent", "in total"). Articles and "each", "every", "all" between
are skipped. "of" is no filter word: "by country of the customer" names the
group's table. Only the question is read; nothing reaches the SQL.
"""

import re

from brutal_sql.graph import Graph
from brutal_sql.runtime.operators.ratio_group_words import PHRASE_ENDS
from brutal_sql.runtime.operators.ratio_words import graph_names, plural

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
