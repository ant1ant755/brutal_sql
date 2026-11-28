"""Unit tests for storing and comparing query results."""

import datetime
from decimal import Decimal

import pytest

from brutal_sql.benchmark.spider.result_rows import (
    comparable_value,
    compare_results,
    json_ready_rows,
    json_ready_value,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        ("x", "x"),
        (3, 3),
        (1.5, 1.5),
        (Decimal("2.50"), 2.5),
        (datetime.date(2026, 3, 1), "2026-03-01"),
        (datetime.datetime(2018, 3, 17, 7, 20, 23), "2018-03-17 07:20:23"),
        (datetime.time(9, 30), "09:30:00"),
        (b"caf\xc3\xa9", "café"),
    ],
)
def test_json_ready_value(value: object, expected: object) -> None:
    assert json_ready_value(value) == expected


def test_json_ready_value_rejects_unknown_type() -> None:
    with pytest.raises(TypeError, match="cannot store a list"):
        json_ready_value([1])


def test_json_ready_rows() -> None:
    assert json_ready_rows([(Decimal("1.0"), "a")]) == ((1.0, "a"),)


def test_comparable_value_treats_numbers_alike() -> None:
    assert comparable_value(5) == comparable_value(Decimal("5.00")) == 5.0
    assert comparable_value(1 / 3) == comparable_value(0.3333334)
    assert comparable_value("19680831") == 19680831.0
    assert comparable_value("USA") == "USA"
    assert comparable_value(" 1e3 ") == 1000.0


def test_matching_results_ignore_order_when_unordered() -> None:
    assert compare_results([(1, "a"), (2, "b")], [(2, "b"), (1.0, "a")], False) is None


def test_matching_ordered_results() -> None:
    assert compare_results([(1,), (2,)], [(1,), (Decimal("2"),)], True) is None


def test_same_rows_in_a_different_order_when_ordered() -> None:
    assert compare_results([(1,), (2,)], [(2,), (1,)], True) == (
        "same rows, different order"
    )


def test_different_rows_are_described() -> None:
    difference = compare_results([("a",), ("b",)], [("a",)], False)
    assert difference == (
        "sqlite has 2 rows, postgres 1; only in sqlite: [('b',)]; "
        "only in postgres: []"
    )


def test_duplicates_count() -> None:
    assert compare_results([(1,), (1,)], [(1,)], False) is not None
