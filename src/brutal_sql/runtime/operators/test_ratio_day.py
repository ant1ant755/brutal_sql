"""A share "by ... date" groups by the day of the date column (ANT-132)."""

import pytest

from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators.ratio_day import (
    day_of,
    group_by_day,
    groups_by_day,
    only_index,
)
from brutal_sql.runtime.operators.test_ratio_group_words import (
    COUNTRY,
    GRAPH,
    ORDER_KEY,
    ORDERED_AT,
    SENT_AT,
)

DAY = 'date_trunc(\'day\', "orders"."ordered_at")'
SQL = "\n".join(
    [
        'SELECT "orders"."ordered_at", SUM("orders"."x") AS "ratio"',
        'FROM "s"."orders" AS "orders"',
        'GROUP BY "orders"."ordered_at"',
    ]
)


@pytest.mark.parametrize(
    "question",
    [
        "share of quantity by order date",
        "share of quantity by order dates",
        "share of quantity per order_date",
        "share of quantity by the order date in UK",
        "share of quantity for each order date, as a percent",
        "share of quantity by ordered at by order date",
    ],
)
def test_a_phrase_ending_in_date_groups_by_the_day(question: str) -> None:
    assert groups_by_day(GRAPH, question, ORDERED_AT)


@pytest.mark.parametrize(
    "question",
    [
        "share of quantity by ordered at",
        "share of quantity by order date, by ordered at",
        "share of quantity by date",
        "share of quantity by order month",
        "date share of quantity",
    ],
)
def test_other_phrases_keep_the_exact_timestamp(question: str) -> None:
    assert not groups_by_day(GRAPH, question, ORDERED_AT)


def test_only_a_date_column_groups_by_the_day() -> None:
    assert not groups_by_day(GRAPH, "share of orders by order", ORDER_KEY)
    assert not groups_by_day(GRAPH, "share of orders by country", COUNTRY)
    assert not groups_by_day(GRAPH, "share of deliveries by delivery date", SENT_AT)


def test_day_of_truncates_to_the_day() -> None:
    assert day_of('"orders"."ordered_at"') == DAY


def test_group_by_day_changes_the_select_item_and_the_group_by() -> None:
    lines = group_by_day(SQL, ORDERED_AT).split("\n")
    assert lines[0] == f'SELECT {DAY} AS "ordered_at", SUM("orders"."x") AS "ratio"'
    assert lines[1] == SQL.split("\n")[1]
    assert lines[2] == f"GROUP BY {DAY}"


def test_group_by_day_refuses_sql_without_one_group_by_line() -> None:
    with pytest.raises(OperatorError, match="one GROUP BY line"):
        group_by_day(SQL.rsplit("\n", 1)[0], ORDERED_AT)
    with pytest.raises(OperatorError, match="one GROUP BY line"):
        group_by_day(f"{SQL}\nGROUP BY 1", ORDERED_AT)


def test_group_by_day_refuses_a_group_not_in_the_select_list() -> None:
    with pytest.raises(OperatorError, match="exactly one item"):
        group_by_day(SQL, ORDER_KEY)
    with pytest.raises(OperatorError):
        group_by_day(SQL.replace("SELECT ", "WITH "), ORDERED_AT)


def test_only_index_needs_exactly_one_item() -> None:
    expression = ORDERED_AT.expression
    assert only_index(["a", expression], ORDERED_AT) == 1
    with pytest.raises(OperatorError):
        only_index([expression, expression], ORDERED_AT)
    with pytest.raises(OperatorError):
        only_index([], ORDERED_AT)
