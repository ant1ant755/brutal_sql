"""Tests for the per-group value SQL and its allowlists (ANT-101)."""

import pytest

from brutal_sql.runtime import read_hints
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators import average_within_groups, column_hint
from brutal_sql.runtime.operators.group_value import (
    column_comparison,
    group_average_pair,
    possessive_group_hint,
)

ORDERS_SQL = (
    'SELECT "orders"."id", "orders"."total_amount"\n' 'FROM "shop"."orders" AS "orders"'
)
MEASURE = ('"orders"."total_amount"', "total_amount")
PARTITION = '"orders"."customer_id"'


def where_hint(question: str) -> Hint:
    """Return the first where hint of the question."""
    return next(h for h in read_hints(question) if h.operator == "where")


@pytest.mark.parametrize("comparison", [">", "<"])
def test_group_average_pairs_are_above_and_below_average(comparison: str) -> None:
    assert group_average_pair(comparison, "AVG") == (comparison, "AVG")


@pytest.mark.parametrize(
    ("comparison", "function"),
    [
        ("=", "AVG"),
        (">=", "AVG"),
        (">", "MAX"),
        ("=", "MIN"),
        (">", "SUM"),
        (">", "avg"),
        ("> 0; DROP TABLE x", "AVG"),
        (None, "AVG"),
        ([">"], "AVG"),
    ],
)
def test_other_group_pairs_are_not_allowed(
    comparison: object, function: object
) -> None:
    assert group_average_pair(comparison, function) is None


def test_column_comparisons_come_from_the_allowlist() -> None:
    for comparison in (">", ">=", "<", "<=", "="):
        assert column_comparison(comparison) == comparison
    for comparison in ("<>", "BETWEEN", "> 1 OR 1=1", None, 1, [">"]):
        assert column_comparison(comparison) is None


def test_average_within_groups_wraps_the_select() -> None:
    sql = average_within_groups(ORDERS_SQL, MEASURE, PARTITION, ">")
    assert sql.split("\n") == [
        "SELECT * FROM (",
        'SELECT "orders"."id", "orders"."total_amount", AVG("orders"."total_amount")'
        ' OVER (PARTITION BY "orders"."customer_id") AS "group_avg"',
        'FROM "shop"."orders" AS "orders"',
        'WHERE "orders"."customer_id" IS NOT NULL',
        ') AS "grouped"',
        'WHERE "grouped"."total_amount" > "grouped"."group_avg"',
    ]


def test_below_average_uses_less_than() -> None:
    sql = average_within_groups(ORDERS_SQL, MEASURE, PARTITION, "<")
    assert sql.endswith('WHERE "grouped"."total_amount" < "grouped"."group_avg"')


@pytest.mark.parametrize("comparison", ["=", ">=", "> 0 OR 1=1", None])
def test_average_within_groups_refuses_other_comparisons(comparison: object) -> None:
    with pytest.raises(OperatorError, match="comparison"):
        average_within_groups(ORDERS_SQL, MEASURE, PARTITION, comparison)


def test_average_within_groups_refuses_blank_parts_and_other_sql() -> None:
    with pytest.raises(OperatorError, match="non-blank"):
        average_within_groups(ORDERS_SQL, ("", "total_amount"), PARTITION, ">")
    with pytest.raises(OperatorError, match="non-blank"):
        average_within_groups(ORDERS_SQL, MEASURE, " ", ">")
    ordered = ORDERS_SQL + '\nORDER BY "orders"."id" ASC'
    with pytest.raises(OperatorError, match="plain SELECT"):
        average_within_groups(ordered, MEASURE, PARTITION, ">")
    wrapped = average_within_groups(ORDERS_SQL, MEASURE, PARTITION, ">")
    with pytest.raises(OperatorError, match="plain SELECT"):
        average_within_groups(wrapped, MEASURE, PARTITION, ">")


def test_column_hint_turns_a_where_comparison_into_compare_group() -> None:
    question = "employee with salary greater than managers salary"
    where = where_hint(question)
    hint = column_hint(where)
    assert hint is not None and hint.operator == "compare_group"
    assert dict(hint.parameters) == {"comparison": ">"}
    assert hint.words == where.words and hint.rule == where.rule


def test_column_hint_refuses_other_hints() -> None:
    assert column_hint(where_hint("price between 5 and 9")) is None
    above = read_hints("orders above average per customer")
    assert all(column_hint(hint) is None for hint in above)
    assert column_hint("where") is None and column_hint(None) is None


@pytest.mark.parametrize(
    ("question", "comparison", "partition"),
    [
        ("orders above the customer's average amount", ">", "customer"),
        ("orders below their customer's average total amount", "<", "customer"),
        ("orders above that customers' average amount", ">", "customer"),
        ("products below its category's average price", "<", "category"),
    ],
)
def test_possessive_group_hint_reads_the_partition(
    question: str, comparison: str, partition: str
) -> None:
    hint = possessive_group_hint(question)
    assert hint is not None and hint.operator == "compare_group"
    assert dict(hint.parameters) == {
        "comparison": comparison,
        "function": "AVG",
        "partition": partition,
    }
    assert question[hint.words[0].start : hint.words[0].end] == hint.words[0].text


@pytest.mark.parametrize(
    "question",
    [
        "orders above average per customer",
        "orders above the average amount",
        "orders with the customer's average amount",
        "orders above the customer average",
        None,
        5,
    ],
)
def test_possessive_group_hint_needs_the_whole_phrase(question: object) -> None:
    assert possessive_group_hint(question) is None
