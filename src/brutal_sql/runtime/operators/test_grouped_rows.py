"""Tests for the fan-out and missing-group checks of a grouped MAX / MIN (ANT-124)."""

import dataclasses

from brutal_sql.runtime.operators.grouped_rows import (
    counts_rows_once,
    is_forward_key,
    keeps_empty_groups,
    rows_not_repeated,
    to_one_step,
)
from brutal_sql.runtime.operators.select_items import output_items
from brutal_sql.runtime.operators.test_compare_grouped import (
    GROUP,
    JOIN_ITEMS,
    LEFT_COUNT,
    LEFT_ORDERS,
)
from brutal_sql.runtime.operators.test_ratio import (
    COUNT_BY_COUNTRY,
    JOIN_CUSTOMER,
    LEFT_COMPLAINTS,
    SUM_BY_COUNTRY,
    shop_graph,
)

GRAPH = shop_graph()
FROM_ORDERS = 'SELECT 1\nFROM "shop"."orders" AS "orders"'
FROM_CUSTOMER = 'SELECT 1\nFROM "shop"."customer" AS "customer"'


def sql_of(start: str, *joins: str) -> str:
    """Return a SELECT with these JOIN lines and a GROUP BY."""
    return "\n".join((start, *joins, GROUP))


def item_named(candidate: object, name: str) -> object:
    """Return the candidate's output item with this name."""
    return next(i for i in output_items(GRAPH, candidate) if i.name == name)


def test_to_one_joins_from_the_table_do_not_repeat_its_rows() -> None:
    assert rows_not_repeated(GRAPH, sql_of(FROM_ORDERS, JOIN_CUSTOMER), "orders")
    assert rows_not_repeated(GRAPH, sql_of(FROM_CUSTOMER, LEFT_ORDERS), "orders")
    nullable = sql_of(FROM_ORDERS, LEFT_COMPLAINTS)
    assert rows_not_repeated(GRAPH, nullable, "complaints")
    semi = FROM_ORDERS + '\nWHERE EXISTS (SELECT 1 FROM "shop"."x" AS "x")'
    assert rows_not_repeated(GRAPH, semi, "orders")


def test_to_many_or_unusual_joins_repeat_or_are_refused() -> None:
    assert not rows_not_repeated(GRAPH, sql_of(FROM_CUSTOMER, LEFT_ORDERS), "customer")
    items = sql_of(FROM_ORDERS, JOIN_CUSTOMER, JOIN_ITEMS)
    assert not rows_not_repeated(GRAPH, items, "orders")
    assert not rows_not_repeated(GRAPH, sql_of(FROM_ORDERS, LEFT_COMPLAINTS), "orders")
    renamed = JOIN_CUSTOMER.replace('AS "customer"', 'AS "buyer"')
    assert not rows_not_repeated(GRAPH, sql_of(FROM_ORDERS, renamed), "orders")
    bracketed = 'LEFT JOIN ("shop"."customer" AS "customer") ON 1 = 1'
    assert not rows_not_repeated(GRAPH, sql_of(FROM_ORDERS, bracketed), "orders")
    assert not rows_not_repeated(GRAPH, "SELECT 1", "orders")


def test_to_one_step_reads_either_side_of_the_on() -> None:
    assert to_one_step(GRAPH, JOIN_CUSTOMER) == ("customer", "orders", "customer")
    flipped = LEFT_ORDERS.removeprefix("LEFT ")
    assert to_one_step(GRAPH, flipped) == ("orders", "orders", "customer")
    unrelated = JOIN_CUSTOMER.replace('"orders"."customer_id"', '"orders"."id"')
    assert to_one_step(GRAPH, unrelated) is None
    assert to_one_step(GRAPH, "WHERE 1 = 1") is None


def test_is_forward_key_allows_a_nullable_key() -> None:
    assert is_forward_key(GRAPH, ("complaints", "order_id"), ("orders", "id"))
    assert not is_forward_key(GRAPH, ("orders", "id"), ("complaints", "order_id"))
    assert not is_forward_key(GRAPH, ("nowhere", "id"), ("orders", "id"))


def test_counts_rows_once_trusts_distinct_counts_max_and_min_only() -> None:
    fanned = dataclasses.replace(
        SUM_BY_COUNTRY,
        sql_template=SUM_BY_COUNTRY.sql_template.replace(
            GROUP, f"{JOIN_ITEMS}\n{GROUP}"
        ),
    )
    total = item_named(fanned, "agg1")
    assert not counts_rows_once(GRAPH, fanned, total)
    assert counts_rows_once(GRAPH, SUM_BY_COUNTRY, item_named(SUM_BY_COUNTRY, "agg1"))
    count = item_named(COUNT_BY_COUNTRY, "count_orders")
    assert counts_rows_once(GRAPH, fanned, count)


def with_group(tail: str) -> object:
    """Return LEFT_COUNT with its GROUP BY line replaced by tail."""
    sql = LEFT_COUNT.sql_template.replace(GROUP, tail)
    return dataclasses.replace(LEFT_COUNT, sql_template=sql)


def test_keeps_empty_groups_needs_a_left_joined_count() -> None:
    count = item_named(LEFT_COUNT, "count_orders")
    assert keeps_empty_groups(GRAPH, LEFT_COUNT, count)
    inner = item_named(COUNT_BY_COUNTRY, "count_orders")
    assert not keeps_empty_groups(GRAPH, COUNT_BY_COUNTRY, inner)


def test_keeps_empty_groups_needs_every_row_of_the_group_table() -> None:
    count = item_named(LEFT_COUNT, "count_orders")
    filtered = with_group(f"WHERE 1 = 1\n{GROUP}")
    assert not keeps_empty_groups(GRAPH, filtered, count)
    by_order = with_group('GROUP BY "orders"."customer_id"')
    assert not keeps_empty_groups(GRAPH, by_order, count)
    by_expression = with_group('GROUP BY lower("customer"."country")')
    assert not keeps_empty_groups(GRAPH, by_expression, count)
