"""Whether the word after "previous" names a row (ANT-133).

"time since previous holiday" names nothing in the schema: no table holds
holidays, so no previous row of any table answers it. The pipeline gives
such a hint no window reading, so the question is refused rather than
answered with the gap between orders. The operator itself still applies
when called directly (as on main); only the pipeline skips the hint.

The word right after the hint's "previous" / "since last" (the hint's own
words blanked, so a partition such as "for each customer" is skipped) is
fine when it is any of these:

* the end of the question, a number or a punctuation mark;
* one of CONNECTORS ("previous for each customer", "previous and ...");
* a word ending in "ed" or "ing" ("previous placed order", "previous
  filed complaint", "previous ordering", "previous booking"), or any word
  right before a graph table's name ("previous paid order");
* one of ROW_WORDS, words that name a row of any table ("previous one",
  "previous row", "previous purchase", "previous date") or a time word
  ("since previous day");
* the start of a graph table's name ("previous order", "previous order
  items"), or a word of a graph table or column name.

Any other word means the hint names something the schema does not hold:
"previous holiday", "previous visit" (on a schema with no visits),
"previous month", "previous trip". ROW_WORDS is a closed list, so a
synonym outside it is refused. Only a previous-row hint is checked; a
running total never reads this word.
"""

import re

from brutal_sql.graph import Graph
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operators.partition_columns import singular
from brutal_sql.runtime.operators.window_sql import PREVIOUS
from brutal_sql.runtime.operators.window_words import (
    TIME_WORDING,
    WORD,
    blank_words,
    kind_words,
    table_named_after,
)
from brutal_sql.sentences.roles import readable_name

FOLLOWING_WORD = re.compile(r"\s+([a-z]+)", re.IGNORECASE)
CONNECTORS = frozenset(
    {
        *("per", "for", "each", "every", "and", "or", "with", "of", "by", "in"),
        *("on", "at", "to", "from", "where", "whose", "which", "that", "who"),
        *("is", "was", "are", "were", "since", "than", "a", "an", "the"),
    }
)
"""Words that may follow "previous" without naming anything."""
ROW_WORDS = frozenset(
    {
        *("one", "ones", "row", "rows", "record", "records", "entry", "entries"),
        *("event", "events", "purchase", "purchases", "transaction"),
        *("transactions", "sale", "sales", "date", "dates", "timestamp"),
        *("buy", "checkout", "payment", "invoice", "request", "submission"),
        *("ticket", "case", "issue", "report", "claim", "incident"),
    }
)
"""Words that name a row of the window's table, whatever the table: a
closed list ("previous buy", "previous ticket"), so a synonym outside it is
refused."""
VERB_ENDINGS = ("ed", "ing")
"""'previous placed order', 'previous ordering', 'previous booking'."""


def names_what_follows(graph: Graph, hint: Hint, question: str) -> bool:
    """Return False if hint is a previous-row hint whose kind word is
    followed by a word that names nothing, as the module docstring says;
    True otherwise."""
    kind = kind_words(hint)
    if hint.parameters.get("kind") != PREVIOUS or kind is None:
        return True
    text = blank_words(question, hint.words)
    found = FOLLOWING_WORD.match(text, kind.end)
    if found is None:
        return True
    word = found.group(1).lower()
    if word in CONNECTORS or word in ROW_WORDS or word.endswith(VERB_ENDINGS):
        return True
    if TIME_WORDING.fullmatch(word) is not None:
        return True
    if table_named_after(graph, text, found.end()) is not None:
        return True
    named = table_named_after(graph, text, kind.end)
    return named is not None or singular(word) in graph_words(graph)


def graph_words(graph: Graph) -> set[str]:
    """Return the singular words of every table and column name of graph."""
    names = [
        name
        for node in graph.nodes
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
