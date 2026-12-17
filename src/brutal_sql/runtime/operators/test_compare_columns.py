"""Tests for when MAX / MIN over the whole table fit a candidate (ANT-100)."""

import copy
import dataclasses

from brutal_sql.candidates import Candidate
from brutal_sql.graph import Graph
from brutal_sql.runtime.operators import CompareOverallOperator, keeps_every_row
from brutal_sql.runtime.operators.compare_columns import reached_by_required_keys
from brutal_sql.runtime.operators.test_compare_overall import ORDERS, make_hint
from brutal_sql.runtime.operators.test_where import orders_candidate, shop_graph

JOIN_CUSTOMER = (
    '\nJOIN "shop"."customer" AS "customer" ON "customer"."id" = '
    '"orders"."customer_id"'
)
LOWEST = {"hint": make_hint(function="MIN", column="orders.total_amount")}


def linked_graph(nullable: bool = False) -> Graph:
    """Return the shop graph with orders.customer_id -> customer.id."""
    graph = copy.deepcopy(shop_graph())
    graph.add_foreign_key(
        "orders", "customer_id", "customer", "id", "a", "b", nullable=nullable
    )
    return graph


def with_sql(suffix: str) -> Candidate:
    """Return ORDERS with suffix added to its SQL."""
    return dataclasses.replace(ORDERS, sql_template=ORDERS.sql_template + suffix)


def test_a_lone_table_keeps_every_row() -> None:
    assert keeps_every_row(linked_graph(), ORDERS, "orders")


def test_a_required_to_one_join_keeps_every_row() -> None:
    assert keeps_every_row(linked_graph(), with_sql(JOIN_CUSTOMER), "orders")
    assert reached_by_required_keys(linked_graph(), "orders", {"customer"}) == {
        "orders",
        "customer",
    }


def test_a_nullable_or_to_many_join_may_drop_rows() -> None:
    joined = with_sql(JOIN_CUSTOMER)
    assert not keeps_every_row(linked_graph(nullable=True), joined, "orders")
    assert not keeps_every_row(linked_graph(), joined, "customer")


def test_a_left_join_keeps_the_preserved_rows() -> None:
    left = with_sql("\nLEFT" + JOIN_CUSTOMER.removeprefix("\n"))
    assert keeps_every_row(linked_graph(nullable=True), left, "orders")


def test_a_where_line_may_drop_rows() -> None:
    filtered = with_sql('\nWHERE "orders"."total_amount" > 5')
    assert not keeps_every_row(linked_graph(), filtered, "orders")
    semi = with_sql("\nWHERE EXISTS (SELECT 1)")
    assert not keeps_every_row(linked_graph(), semi, "orders")


def test_the_lowest_applies_only_where_every_row_is_kept() -> None:
    operator = CompareOverallOperator(linked_graph())
    assert operator.applies_to(ORDERS, LOWEST)
    assert operator.applies_to(with_sql(JOIN_CUSTOMER), LOWEST)
    filtered = with_sql('\nWHERE "orders"."id" > 1')
    assert not operator.applies_to(filtered, LOWEST)


def test_an_average_applies_whatever_the_candidate_keeps() -> None:
    operator = CompareOverallOperator(linked_graph(nullable=True))
    average = {"hint": make_hint(comparison=">", column="orders.total_amount")}
    assert operator.applies_to(with_sql(JOIN_CUSTOMER), average)
    assert operator.applies_to(with_sql('\nWHERE "orders"."id" > 1'), average)
    assert operator.applies_to(orders_candidate("id", "total_amount"), average)
