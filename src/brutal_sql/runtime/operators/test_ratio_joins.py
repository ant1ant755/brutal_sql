"""Tests for when a share's groups split the measure rows once (ANT-102)."""

import dataclasses

from brutal_sql.runtime.operators.ratio_joins import (
    is_required_forward_key,
    join_step,
    join_steps,
    splits_measure_rows,
)
from brutal_sql.runtime.operators.test_ratio import (
    COUNT,
    COUNT_BY_COUNTRY,
    OPERATOR,
    ratio_parameters,
    shop_graph,
)

GRAPH = shop_graph()
FROM_ORDERS = 'SELECT 1\nFROM "shop"."orders" AS "orders"'
JOIN_CUSTOMER = (
    'JOIN "shop"."customer" AS "customer" ON "customer"."id" = '
    '"orders"."customer_id"'
)
JOIN_ITEMS = (
    'JOIN "shop"."order_items" AS "order_items" ON '
    '"order_items"."order_id" = "orders"."id"'
)
JOIN_COMPLAINTS = (
    'JOIN "shop"."complaints" AS "complaints" ON '
    '"complaints"."order_id" = "orders"."id"'
)
GROUP = '\nGROUP BY "customer"."country"'


def sql_of(*joins: str) -> str:
    """Return a SELECT over orders with these JOIN lines and a GROUP BY."""
    return "\n".join((FROM_ORDERS, *joins)) + GROUP


def test_a_required_to_one_join_splits_the_measure_rows() -> None:
    assert splits_measure_rows(GRAPH, sql_of(JOIN_CUSTOMER), "orders")
    assert splits_measure_rows(GRAPH, FROM_ORDERS + GROUP, "orders")
    assert splits_measure_rows(GRAPH, sql_of(JOIN_ITEMS, JOIN_CUSTOMER), "order_items")


def test_to_many_left_or_nullable_joins_do_not_split_them() -> None:
    assert not splits_measure_rows(GRAPH, sql_of(JOIN_CUSTOMER), "customer")
    assert not splits_measure_rows(GRAPH, sql_of(JOIN_ITEMS, JOIN_CUSTOMER), "orders")
    left = sql_of("LEFT " + JOIN_CUSTOMER)
    assert not splits_measure_rows(GRAPH, left, "orders")
    nullable = sql_of(JOIN_COMPLAINTS)
    assert not splits_measure_rows(GRAPH, nullable, "complaints")
    assert not splits_measure_rows(GRAPH, sql_of(JOIN_CUSTOMER), "products")


def test_unusual_lines_are_refused() -> None:
    renamed = JOIN_CUSTOMER.replace('AS "customer"', 'AS "buyer"')
    assert join_steps(GRAPH, sql_of(renamed)) is None
    composite = JOIN_CUSTOMER + ' AND "customer"."id" = 1'
    assert join_steps(GRAPH, sql_of(composite)) is None
    subquery = 'JOIN (SELECT 1) AS "customer" ON "customer"."id" = "orders"."id"'
    assert join_steps(GRAPH, sql_of(subquery)) is None
    assert join_steps(GRAPH, "SELECT 1") is None
    bracketed = 'SELECT 1\nFROM ("shop"."orders" AS "orders")' + GROUP
    assert join_steps(GRAPH, bracketed) is None


def test_join_step_reads_the_key_side() -> None:
    assert join_step(GRAPH, JOIN_CUSTOMER) == ("customer", "orders", "customer")
    assert join_step(GRAPH, JOIN_ITEMS) == ("order_items", "order_items", "orders")
    other = JOIN_CUSTOMER.replace('"orders"."customer_id"', '"complaints"."id"')
    assert join_step(GRAPH, other) is None
    unrelated = JOIN_CUSTOMER.replace('ON "customer"', 'ON "orders"')
    assert join_step(GRAPH, unrelated) is None


def test_is_required_forward_key() -> None:
    key, customer = ("orders", "customer_id"), ("customer", "id")
    assert is_required_forward_key(GRAPH, key, customer)
    assert not is_required_forward_key(GRAPH, customer, key)
    complaint = (("complaints", "order_id"), ("orders", "id"))
    assert not is_required_forward_key(GRAPH, *complaint), "nullable key"
    assert not is_required_forward_key(GRAPH, ("nowhere", "x"), customer)


def test_a_count_reached_through_a_third_table_gets_no_share() -> None:
    through_complaints = dataclasses.replace(
        COUNT_BY_COUNTRY,
        sql_template=(
            f'SELECT "customer"."country", {COUNT} AS "count_orders"\n'
            'FROM "shop"."customer" AS "customer"\nLEFT JOIN "shop"."complaints" '
            'AS "complaints" ON "complaints"."order_id" = "customer"."id"\n'
            'LEFT JOIN "shop"."orders" AS "orders" ON "orders"."id" = '
            '"complaints"."order_id"' + GROUP
        ),
    )
    parameters = ratio_parameters("share of orders by country")
    assert OPERATOR.applies_to(COUNT_BY_COUNTRY, parameters)
    assert not OPERATOR.applies_to(through_complaints, parameters)
