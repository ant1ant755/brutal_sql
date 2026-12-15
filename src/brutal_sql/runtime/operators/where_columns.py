"""Choose the output column a WHERE value filters (M5.05).

A value fits an output column when:

* an enum label is one of that column's labels (Value.columns);
* a date range meets a column with role date;
* a number meets a column with role measure, or a COUNT or AGG aggregate.

Only the candidate's output columns are considered: a stray enum match on a
column the candidate does not show is ignored. When several columns fit, the
one whose name is nearest to the value in the question wins ("orders with
total amount more than 100" picks total_amount); a column the question does
not name comes after those it names, then output order decides.
"""

import re
from collections.abc import Sequence

from brutal_sql.graph import ColumnRole
from brutal_sql.runtime.hints import MatchedWords
from brutal_sql.runtime.operators.select_items import COUNT_PREFIX, OutputItem
from brutal_sql.runtime.value_model import Value, ValueKind
from brutal_sql.sentences.roles import readable_name

ENUM_COMPARISONS = (None, "=")
"""An enum label is only ever equal to a column; None means "=" too."""


def fits(item: OutputItem, value: Value) -> bool:
    """Return True if value can filter the output column item."""
    if value.kind is ValueKind.ENUM:
        return (
            not item.is_aggregate
            and item.column in value.columns
            and value.comparison in ENUM_COMPARISONS
        )
    if value.kind is ValueKind.DATE:
        return not item.is_aggregate and item.role is ColumnRole.DATE
    return item.role is ColumnRole.MEASURE


def choose_column(
    items: Sequence[OutputItem], value: Value, question: str | None = None
) -> OutputItem | None:
    """Return the output column the value filters, or None if none fits.

    question is the text the value came from; without it the first fitting
    column in output order is chosen.
    """
    fitting = [item for item in items if fits(item, value)]
    if not fitting:
        return None
    ranked = [
        (_distance_rank(question, item, value.words), index, item)
        for index, item in enumerate(fitting)
    ]
    return min(ranked, key=lambda entry: (entry[0], entry[1]))[2]


def mention_names(item: OutputItem) -> tuple[str, ...]:
    """Return the words a question may use to name the output column."""
    if item.is_aggregate and item.name.startswith(COUNT_PREFIX):
        return (item.words, readable_name(item.column.table))
    return (item.words, readable_name(item.column.column))


def _distance_rank(
    question: str | None, item: OutputItem, words: MatchedWords
) -> tuple[int, int]:
    """Return (0, distance) when the question names item, else (1, 0)."""
    if question is None:
        return (1, 0)
    distances = [
        _gap(match.span(), words)
        for name in mention_names(item)
        for match in _name_pattern(name).finditer(question)
    ]
    return (0, min(distances)) if distances else (1, 0)


def _gap(span: tuple[int, int], words: MatchedWords) -> int:
    """Return the characters between a name's span and the value's words."""
    start, end = span
    if end <= words.start:
        return words.start - end
    return max(start - words.end, 0)


def _name_pattern(name: str) -> re.Pattern[str]:
    """Return a whole-word, case-insensitive pattern for a column's name."""
    parts = [re.escape(part) for part in name.split()]
    return re.compile(r"(?<!\w)" + r"[\s_]+".join(parts) + r"(?!\w)", re.IGNORECASE)
