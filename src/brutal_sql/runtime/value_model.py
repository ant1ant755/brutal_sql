"""The literal values a question supplies for value slots (M5.04).

A Value is one literal found in the question: a number ("more than 3"), a
date range ("after March 2024") or an enum label ("status pending"), with the
words it came from, their position and, when the question says so, the
comparison that goes with it:

    Value(NUMBER, 3, words "3", comparison ">", comparison_words "more than")

A value only ever reaches SQL as a bound query parameter (graph/value_slot.py
and sql/value_slot_sql.py). Error messages here name types, never the text of
the question or a value.
"""

from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from brutal_sql.graph import TableColumn, ValueType
from brutal_sql.runtime.hints import MatchedWords
from brutal_sql.runtime.operator import OperatorError

COMPARISONS = (">", ">=", "<", "<=", "=")


class ValueKind(StrEnum):
    """What kind of literal a value is."""

    NUMBER = "number"
    DATE = "date"
    ENUM = "enum"


VALUE_TYPES = {
    ValueKind.NUMBER: ValueType.NUMBER,
    ValueKind.DATE: ValueType.DATE,
    ValueKind.ENUM: ValueType.TEXT,
}


@dataclass(frozen=True)
class DateRange:
    """The days from start up to, but not including, end: [start, end).

    "March 2024" is [2024-03-01, 2024-04-01); "2024-03-01" is one day,
    [2024-03-01, 2024-03-02).
    """

    start: date
    end: date

    def __post_init__(self) -> None:
        for bound in (self.start, self.end):
            if not isinstance(bound, date) or isinstance(bound, datetime):
                raise OperatorError(
                    f"a date range needs dates, got {type(bound).__name__}"
                )
        if self.start >= self.end:
            raise OperatorError("a date range must start before it ends")


@dataclass(frozen=True)
class Value:
    """One literal of the question, with its words and comparison.

    value is an int or Decimal for a number, a DateRange for a date and the
    label as the schema spells it for an enum. columns lists every column
    (mirror columns included) that has the enum label; it is () for numbers
    and dates. comparison is one of COMPARISONS, or None when the question
    has no comparison words for the value (an enum then means "=").
    """

    kind: ValueKind
    value: int | Decimal | DateRange | str
    words: MatchedWords
    columns: tuple[TableColumn, ...] = ()
    comparison: str | None = None
    comparison_words: MatchedWords | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.kind, ValueKind):
            raise OperatorError(
                f"kind must be a ValueKind, got {type(self.kind).__name__}"
            )
        _check_value(self.kind, self.value)
        _check_columns(self.kind, self.columns)
        if not isinstance(self.words, MatchedWords):
            raise OperatorError("words must be MatchedWords")
        _check_comparison(self.comparison, self.comparison_words)

    @property
    def value_type(self) -> ValueType:
        """The value slot type this value fills: an enum label is TEXT."""
        return VALUE_TYPES[self.kind]

    def with_comparison(self, comparison: str, words: MatchedWords) -> "Value":
        """Return a copy of the value paired with a comparison and its words."""
        return replace(self, comparison=comparison, comparison_words=words)


def _check_value(kind: ValueKind, value: object) -> None:
    """Raise OperatorError if value does not have the type its kind needs."""
    if kind is ValueKind.NUMBER:
        valid = isinstance(value, (int, Decimal)) and not isinstance(value, bool)
    elif kind is ValueKind.DATE:
        valid = isinstance(value, DateRange)
    else:
        valid = isinstance(value, str) and value != ""
    if not valid:
        raise OperatorError(f"a {kind} value cannot be of type {type(value).__name__}")


def _check_columns(kind: ValueKind, columns: object) -> None:
    """Raise OperatorError unless only an enum value has (some) columns."""
    if not isinstance(columns, tuple) or not all(
        isinstance(column, TableColumn) for column in columns
    ):
        raise OperatorError("columns must be a tuple of TableColumn")
    if (kind is ValueKind.ENUM) != bool(columns):
        raise OperatorError("an enum value needs columns; other values have none")


def _check_comparison(comparison: object, words: object) -> None:
    """Raise OperatorError unless comparison and its words are both set or not."""
    if comparison is None and words is None:
        return
    if comparison not in COMPARISONS:
        raise OperatorError(f"comparison must be one of {COMPARISONS}")
    if not isinstance(words, MatchedWords):
        raise OperatorError("a comparison needs the MatchedWords it came from")


def overlaps(first: MatchedWords, second: MatchedWords) -> bool:
    """Return True if the two spans of the question share a character."""
    return first.start < second.end and second.start < first.end


def is_strictly_inside(inner: MatchedWords, outer: MatchedWords) -> bool:
    """Return True if inner lies within outer and is shorter than it."""
    inside = outer.start <= inner.start and inner.end <= outer.end
    return inside and (inner.end - inner.start) < (outer.end - outer.start)


def drop_contained(values: list[Value]) -> list[Value]:
    """Return the values whose words do not lie strictly inside another's."""
    return [
        value
        for value in values
        if not any(is_strictly_inside(value.words, other.words) for other in values)
    ]


def words_of(question: str, start: int, end: int) -> MatchedWords:
    """Return the MatchedWords for question[start:end]."""
    return MatchedWords(question[start:end], start, end)
