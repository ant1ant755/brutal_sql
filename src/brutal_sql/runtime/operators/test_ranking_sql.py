"""Tests for the ranking SQL of the top-N-per-group operator (ANT-99)."""

import pytest

from brutal_sql.graph import TableColumn, ValueSlot
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators import rank_function, rank_slot, rank_within_groups
from brutal_sql.runtime.operators.ranking_sql import RANK, ROW_NUMBER

PLAIN = 'SELECT "orders"."id", "orders"."customer_id"\nFROM "shop"."orders" AS "orders"'
PARTITION = '"orders"."customer_id"'
ORDER = '"orders"."ordered_at"'


def ranked(sql: str = PLAIN, function: str = ROW_NUMBER, **changes: object) -> str:
    """Return rank_within_groups of sql, with the default arguments changed."""
    arguments = {
        "partition_expression": PARTITION,
        "order_expression": ORDER,
        "direction": "DESC",
        "slot": rank_slot(1),
        **changes,
    }
    return rank_within_groups(sql, function, **arguments)


@pytest.mark.parametrize(
    "question",
    ["latest 2 orders per customer including ties", "top 3 per store, with TIES"],
)
def test_ties_wording_picks_rank(question: str) -> None:
    assert rank_function(question) == RANK


@pytest.mark.parametrize(
    "question", ["latest 2 orders per customer", "neckties per store", None, 3]
)
def test_without_ties_wording_row_number_is_used(question: object) -> None:
    assert rank_function(question) == ROW_NUMBER


def test_rank_slot_is_a_bound_number_compared_with_at_most() -> None:
    slot = rank_slot(2)
    assert slot.slot_id == "value2"
    assert slot.column == TableColumn("ranked", "rn")
    assert slot.operators == ("<=",)
    assert slot.accepts(3) and not slot.accepts("3")


def test_rank_within_groups_wraps_the_select() -> None:
    assert ranked().split("\n") == [
        "SELECT * FROM (",
        'SELECT "orders"."id", "orders"."customer_id", ROW_NUMBER() OVER '
        '(PARTITION BY "orders"."customer_id" ORDER BY "orders"."ordered_at" '
        'DESC NULLS LAST) AS "rn"',
        'FROM "shop"."orders" AS "orders"',
        ') AS "ranked"',
        'WHERE "ranked"."rn" {op1} {value1}',
    ]


def test_rank_within_groups_with_rank_and_asc() -> None:
    sql = ranked(function=RANK, direction="ASC", slot=rank_slot(3))
    assert 'RANK() OVER (PARTITION BY "orders"."customer_id" ORDER BY' in sql
    assert "ASC NULLS LAST" in sql
    assert sql.endswith('WHERE "ranked"."rn" {op3} {value3}')


@pytest.mark.parametrize("function", ["DENSE_RANK", "row_number", "", None])
def test_function_outside_the_allowlist_raises(function: object) -> None:
    with pytest.raises(OperatorError, match="function must be one of"):
        ranked(function=function)


@pytest.mark.parametrize("direction", ["desc", "DESC; DROP", None])
def test_direction_outside_the_allowlist_raises(direction: object) -> None:
    with pytest.raises(OperatorError, match="direction"):
        ranked(direction=direction)


@pytest.mark.parametrize("field", ["partition_expression", "order_expression"])
def test_blank_expression_raises(field: str) -> None:
    with pytest.raises(OperatorError, match="non-blank"):
        ranked(**{field: " "})


def test_slot_that_is_not_a_rank_slot_raises() -> None:
    other = ValueSlot("value1", TableColumn("orders", "id"))
    with pytest.raises(OperatorError, match="rank slot"):
        ranked(slot=other)
    with pytest.raises(OperatorError, match="rank slot"):
        ranked(slot="value1")


@pytest.mark.parametrize(
    "sql",
    [
        PLAIN + '\nORDER BY "orders"."id" ASC',
        "WITH x AS (SELECT 1)\nSELECT * FROM x",
        ranked(),
    ],
)
def test_sql_that_is_not_plain_or_already_sorted_raises(sql: str) -> None:
    with pytest.raises(OperatorError, match="plain SELECT"):
        ranked(sql)
