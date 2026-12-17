"""When a number of the question filters the window value (M5.12).

A number is a filter on the window value only when the question ties its
comparison to that value explicitly; anything less clear is left to WHERE
and the operator does not apply:

* a date gap: "more than 30 days since / between / after / from ...", or
  "gaps of more than 30 days";
* a running total or a change: the comparison follows the window words
  with nothing but their own words between them: the table after
  "previous", "of / in <the measure>", the partition words, and "is",
  "was", "of" ... So "running total of total amount per customer is more
  than 10" filters the running total, while "running total of total
  amount per customer and total amount more than 5" or "... where total
  amount is more than 5" does not: there the number belongs to the row's
  own total amount.

The value needs comparison words ("more than"); a bare number is never a
filter.
"""

import re

from brutal_sql.graph import ColumnRole, Graph
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operators.select_items import OutputItem
from brutal_sql.runtime.operators.where_columns import mention_names
from brutal_sql.runtime.operators.window_words import (
    WORD,
    blank_words,
    kind_words,
    table_names,
)
from brutal_sql.runtime.value_model import COMPARISONS, Value, ValueKind

FILLER = frozenset({"is", "was", "are", "be", "of", "a", "the"})
"""Words that may stand between the window words and the comparison."""
DAYS_AFTER = re.compile(r"\s*days?(?!\w)", re.IGNORECASE)
DAYS_SINCE = re.compile(r"\s*days?\s+(?:since|between|after|from)(?!\w)", re.I)
GAP_BEFORE = re.compile(r"(?<!\w)gaps?(?:\s+(?:is|was|of))?\s*$", re.IGNORECASE)


def is_window_filter(
    graph: Graph, question: str, value: Value, hint: Hint, target: OutputItem
) -> bool:
    """Return True if value filters the window value of target, as the
    module docstring says."""
    if value.kind is not ValueKind.NUMBER or value.comparison not in COMPARISONS:
        return False
    start = min(value.words.start, value.comparison_words.start)
    if target.role is ColumnRole.DATE:
        return is_days_gap(question, value, start)
    if DAYS_AFTER.match(question, value.words.end):
        return False
    return follows_window_words(graph, question, hint, target, start)


def is_days_gap(question: str, value: Value, start: int) -> bool:
    """Return True if the number is a gap in days: "30 days since ..." or
    "gaps of more than 30 days". start is where its comparison begins."""
    if DAYS_SINCE.match(question, value.words.end):
        return True
    in_days = DAYS_AFTER.match(question, value.words.end) is not None
    return in_days and GAP_BEFORE.search(question[:start]) is not None


def follows_window_words(
    graph: Graph, question: str, hint: Hint, target: OutputItem, start: int
) -> bool:
    """Return True if only the window's own words and filler words stand
    between the window words and start, the comparison's first character."""
    kind = kind_words(hint)
    if kind is None or start < kind.end:
        return False
    text = blank_words(question, hint.words)[kind.end : start].lower()
    words = WORD.findall(text)
    tables = [name.split() for node in graph.nodes for name in table_names(node.name)]
    words = _without_prefix(words, tables)
    own = [name.lower().split() for name in mention_names(target)]
    of_own = [[joint, *name] for joint in ("of", "in") for name in own]
    words = _without_prefix(words, of_own + own)
    return all(word in FILLER for word in words)


def _without_prefix(words: list[str], prefixes: list[list[str]]) -> list[str]:
    """Return words without the longest of prefixes it starts with."""
    found = [len(p) for p in prefixes if p and words[: len(p)] == p]
    return words[max(found, default=0) :]
