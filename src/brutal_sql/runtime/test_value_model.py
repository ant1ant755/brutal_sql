"""Tests for the Value model of the value extractor (ANT-95)."""

from datetime import date, datetime
from decimal import Decimal

import pytest

from brutal_sql.graph import TableColumn, ValueType
from brutal_sql.runtime import DateRange, MatchedWords, OperatorError, Value, ValueKind
from brutal_sql.runtime.value_model import (
    drop_contained,
    is_strictly_inside,
    overlaps,
    words_of,
)

WORDS = MatchedWords("3", 10, 11)
STATUS = TableColumn("orders", "status")
MARCH = DateRange(date(2024, 3, 1), date(2024, 4, 1))


@pytest.mark.parametrize(
    "kind, value, columns, value_type",
    [
        (ValueKind.NUMBER, 3, (), ValueType.NUMBER),
        (ValueKind.NUMBER, Decimal("2.5"), (), ValueType.NUMBER),
        (ValueKind.DATE, MARCH, (), ValueType.DATE),
        (ValueKind.ENUM, "pending", (STATUS,), ValueType.TEXT),
    ],
)
def test_a_value_maps_its_kind_to_a_value_slot_type(
    kind: ValueKind, value: object, columns: tuple, value_type: ValueType
) -> None:
    assert Value(kind, value, WORDS, columns).value_type is value_type


@pytest.mark.parametrize(
    "kind, value",
    [
        (ValueKind.NUMBER, 2.5),
        (ValueKind.NUMBER, True),
        (ValueKind.NUMBER, "3"),
        (ValueKind.DATE, date(2024, 3, 1)),
        (ValueKind.ENUM, 3),
    ],
)
def test_a_value_of_the_wrong_type_is_rejected(kind: ValueKind, value: object) -> None:
    columns = (STATUS,) if kind is ValueKind.ENUM else ()
    with pytest.raises(OperatorError, match="cannot be of type"):
        Value(kind, value, WORDS, columns)  # type: ignore[arg-type]


def test_an_empty_enum_label_is_rejected() -> None:
    with pytest.raises(OperatorError, match="cannot be of type"):
        Value(ValueKind.ENUM, "", WORDS, (STATUS,))


def test_a_wrong_type_message_does_not_repeat_the_value() -> None:
    with pytest.raises(OperatorError) as raised:
        Value(ValueKind.NUMBER, "secret-text", WORDS)  # type: ignore[arg-type]
    assert "secret-text" not in str(raised.value), "message repeats the value"


def test_an_enum_needs_columns_and_others_have_none() -> None:
    with pytest.raises(OperatorError, match="needs columns"):
        Value(ValueKind.ENUM, "pending", WORDS)
    with pytest.raises(OperatorError, match="needs columns"):
        Value(ValueKind.NUMBER, 3, WORDS, (STATUS,))
    with pytest.raises(OperatorError, match="tuple of TableColumn"):
        Value(ValueKind.ENUM, "pending", WORDS, [STATUS])  # type: ignore[arg-type]


def test_kind_and_words_are_checked() -> None:
    with pytest.raises(OperatorError, match="ValueKind"):
        Value("number", 3, WORDS)  # type: ignore[arg-type]
    with pytest.raises(OperatorError, match="MatchedWords"):
        Value(ValueKind.NUMBER, 3, ("3", 0, 1))  # type: ignore[arg-type]


def test_with_comparison_returns_a_paired_copy() -> None:
    value = Value(ValueKind.NUMBER, 3, WORDS)
    words = MatchedWords("more than", 0, 9)
    paired = value.with_comparison(">", words)
    assert (paired.comparison, paired.comparison_words) == (">", words)
    assert value.comparison is None


@pytest.mark.parametrize(
    "comparison, words",
    [("BETWEEN", WORDS), ("LIKE", WORDS), (">", None), (None, WORDS)],
)
def test_an_invalid_comparison_is_rejected(comparison: object, words: object) -> None:
    with pytest.raises(OperatorError, match="comparison"):
        Value(ValueKind.NUMBER, 3, WORDS, (), comparison, words)  # type: ignore


def test_a_date_range_keeps_start_and_end() -> None:
    assert (MARCH.start, MARCH.end) == (date(2024, 3, 1), date(2024, 4, 1))


@pytest.mark.parametrize(
    "start, end, message",
    [
        (date(2024, 4, 1), date(2024, 3, 1), "start before"),
        (date(2024, 3, 1), date(2024, 3, 1), "start before"),
        (datetime(2024, 3, 1), date(2024, 4, 1), "needs dates"),
        ("2024-03-01", date(2024, 4, 1), "needs dates"),
    ],
)
def test_an_invalid_date_range_is_rejected(
    start: object, end: object, message: str
) -> None:
    with pytest.raises(OperatorError, match=message):
        DateRange(start, end)  # type: ignore[arg-type]


def test_overlap_and_containment_helpers() -> None:
    long = MatchedWords("partially shipped", 0, 17)
    short = MatchedWords("shipped", 10, 17)
    other = MatchedWords("x", 17, 18)
    assert overlaps(long, short) and not overlaps(long, other)
    assert is_strictly_inside(short, long) and not is_strictly_inside(long, long)
    values = [
        Value(ValueKind.ENUM, "partially shipped", long, (STATUS,)),
        Value(ValueKind.ENUM, "shipped", short, (STATUS,)),
    ]
    assert drop_contained(values) == values[:1]


def test_words_of_cuts_the_question_at_the_span() -> None:
    assert words_of("more than 3", 10, 11) == MatchedWords("3", 10, 11)
    assert words_of("abc", 1, 1) == MatchedWords("", 1, 1)
