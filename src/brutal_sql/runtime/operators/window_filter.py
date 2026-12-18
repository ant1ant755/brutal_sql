"""When a number of the question filters the window value (M5.12).

A number is a filter on the window value only when the question ties its
comparison to that value explicitly; anything less clear is left to WHERE
and the operator does not apply:

* a date gap: the number in days reaches the window's kind word with only
  "since / between them and / after / from", "the / their" and a
  possessive between them ("more than 30 days since the customer's
  previous order", "gaps of more than 30 days since previous order"), or
  follows the window words as below ("time since previous order is more
  than 30 days"). "3 days after ordered" or "30 days since signup" are
  never the gap;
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
TO_PREVIOUS = re.compile(
    r"\s*days?\s+(?:(?P<to>since|between\s+them\s+and|after|from)\s+)?"
    r"(?:(?:the|their|its|that)\s+)?(?:[a-z_]+(?:'s|\u2019s)\s+)?",
    re.IGNORECASE,
)
"""From the number to the window's kind word: " days since the customer's "."""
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
        return is_days_gap(question, value, hint, start) or (
            DAYS_AFTER.match(question, value.words.end) is not None
            and follows_window_words(graph, question, hint, target, start)
        )
    if DAYS_AFTER.match(question, value.words.end):
        return False
    return follows_window_words(graph, question, hint, target, start)


def is_days_gap(question: str, value: Value, hint: Hint, start: int) -> bool:
    """Return True if the number is the gap to the previous row in days.

    "30 days since (the / their) previous ..." or "30 days between them and
    the previous ...": only these words stand between the number and the
    window's kind word. Without since / between / after / from, the number
    must follow "gap(s) of": "gaps of more than 30 days since previous
    order". start is where the number's comparison begins. "3 days after
    ordered" or "30 days since signup" never reach the kind word, so they
    are not the gap.
    """
    kind = kind_words(hint)
    if kind is None or kind.start < value.words.end:
        return False
    text = blank_words(question, [w for w in hint.words if w != kind])
    found = TO_PREVIOUS.fullmatch(text, value.words.end, kind.start)
    if found is None:
        return False
    if found.group("to") or kind.text.lower().startswith("since"):
        return True
    return GAP_BEFORE.search(question[:start]) is not None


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
