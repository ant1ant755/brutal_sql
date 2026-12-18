"""Tests for rows_are_table_rows (ANT-103): which joins keep one table's rows."""

from brutal_sql.runtime.operators.test_window import (
    FROM,
    JOIN_CUSTOMER,
    JOIN_ORDERS,
    shop_graph,
)
from brutal_sql.runtime.operators.window_rows import rows_are_table_rows

GRAPH = shop_graph()
SELECT = 'SELECT "orders"."id"'
ITEMS = "\n".join(
    (SELECT, FROM["order_items"], JOIN_ORDERS.format("order_items"), JOIN_CUSTOMER)
)
LEFT_ORDERS = "LEFT " + JOIN_ORDERS.format("complaints")


def sql(*lines: str) -> str:
    """Return a SELECT with the given FROM and JOIN lines."""
    return "\n".join((SELECT,) + lines)


def test_inner_to_one_joins_keep_the_row_table_rows() -> None:
    assert rows_are_table_rows(GRAPH, ITEMS, "order_items")
    assert rows_are_table_rows(GRAPH, sql(FROM["orders"]), "orders")
    customer_first = sql(
        FROM["customer"],
        'JOIN "shop"."orders" AS "orders" ON "orders"."customer_id" = '
        '"customer"."id"',
    )
    assert rows_are_table_rows(GRAPH, customer_first, "orders")


def test_a_left_join_to_one_keeps_the_rows() -> None:
    assert rows_are_table_rows(
        GRAPH, sql(FROM["complaints"], LEFT_ORDERS), "complaints"
    )


def test_joins_that_repeat_rows_are_refused() -> None:
    assert not rows_are_table_rows(GRAPH, ITEMS, "orders")
    assert not rows_are_table_rows(GRAPH, ITEMS, "customer")
    left_many = sql(
        FROM["customer"],
        'LEFT JOIN "shop"."orders" AS "orders" ON "orders"."customer_id" = '
        '"customer"."id"',
    )
    assert not rows_are_table_rows(GRAPH, left_many, "orders")
    assert not rows_are_table_rows(GRAPH, left_many, "customer")


def test_joins_that_drop_rows_are_refused() -> None:
    nullable_inner = sql(FROM["complaints"], JOIN_ORDERS.format("complaints"))
    assert not rows_are_table_rows(GRAPH, nullable_inner, "complaints")
    after_left = sql(FROM["complaints"], LEFT_ORDERS, JOIN_CUSTOMER)
    assert not rows_are_table_rows(GRAPH, after_left, "complaints")
    filtered = sql(FROM["orders"], 'WHERE "orders"."id" > 1')
    assert not rows_are_table_rows(GRAPH, filtered, "orders")


def test_unusual_lines_and_unknown_tables_are_refused() -> None:
    renamed = sql('FROM "shop"."orders" AS "o"')
    assert not rows_are_table_rows(GRAPH, renamed, "o")
    bracketed = sql(FROM["orders"], "LEFT JOIN (SELECT 1) AS x ON true")
    assert not rows_are_table_rows(GRAPH, bracketed, "orders")
    not_a_key = sql(
        FROM["orders"],
        'JOIN "shop"."customer" AS "customer" ON "customer"."id" = "orders"."id"',
    )
    assert not rows_are_table_rows(GRAPH, not_a_key, "orders")
    assert not rows_are_table_rows(GRAPH, sql(FROM["orders"]), "customer")
    assert not rows_are_table_rows(GRAPH, SELECT, "orders")
