"""Whether the word after "previous" names a row (ANT-133).

"time since previous holiday" asks for the time since something no table
holds, so no previous row of any table answers it. The pipeline gives such
a hint no window reading, so the question is refused rather than answered
with the gap between orders. The operator itself still applies when called
directly (as on main); only the pipeline skips the hint.

The word right after the hint's "previous" / "since last" (the hint's own
words blanked, so a partition such as "for each customer" is skipped) is
refused only when it is one of DENY_WORDS (singular or plural): calendar
and life-event nouns such as "holiday", "visit", "trip", "month", "week",
"year". Even then it is fine when it starts a graph table's name or is a
word of a graph table or column name, so a schema that holds visits still
gets "time since previous visit".

Every other word keeps main's behaviour: an unlisted row synonym
("previous bill", "previous receipt", "previous booking") is still
answered with the row table's gap, and a word that is not on the list but
names nothing ("previous red") also keeps main's plain gap. The list is a
deny-list on purpose: an allow-list of row synonyms can never be complete,
and each missing synonym would turn an answer main gives into a refusal.
Only a previous-row hint is checked; a running total never reads this word.
"""

import re

from brutal_sql.graph import Graph
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operators.partition_columns import singular
from brutal_sql.runtime.operators.window_sql import PREVIOUS
from brutal_sql.runtime.operators.window_words import (
    WORD,
    blank_words,
    kind_words,
    table_named_after,
)
from brutal_sql.sentences.roles import readable_name

FOLLOWING_WORD = re.compile(r"\s+([a-z]+)", re.IGNORECASE)
DENY_WORDS = frozenset(
    {
        *("holiday", "visit", "trip", "vacation", "season", "month", "week"),
        *("year", "weekend", "birthday", "wedding", "meeting", "evening"),
    }
)
"""Singular nouns that name no row of a shop-like table: the time since the
previous one is not a gap between the table's rows."""


def names_what_follows(graph: Graph, hint: Hint, question: str) -> bool:
    """Return False if hint is a previous-row hint whose kind word is
    followed by one of DENY_WORDS that names no graph table or column, as
    the module docstring says; True otherwise."""
    kind = kind_words(hint)
    if hint.parameters.get("kind") != PREVIOUS or kind is None:
        return True
    text = blank_words(question, hint.words)
    found = FOLLOWING_WORD.match(text, kind.end)
    if found is None or singular(found.group(1)) not in DENY_WORDS:
        return True
    if table_named_after(graph, text, kind.end) is not None:
        return True
    return singular(found.group(1)) in graph_words(graph)


def graph_words(graph: Graph) -> set[str]:
    """Return the singular words of every physical table and column name of
    graph; mirror and derived nodes repeat a table's names, so they are
    skipped."""
    names = [
        name
        for node in graph.nodes
        if node.mirror_of is None and node.derived_from is None
        for name in (
            node.name,
            *(attribute.name for attribute in node.attributes),
            *(attribute.readable_name for attribute in node.attributes),
        )
    ]
    return {
        singular(word)
        for name in names
        for word in WORD.findall(readable_name(name).lower())
    }
