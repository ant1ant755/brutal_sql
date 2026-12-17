"""Tests for finding one-row groups of a top-N per group (ANT-99, round 2)."""

import dataclasses

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.graph import Edge, EdgeType, EntityNode, Graph
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators import TopNPerGroupOperator
from brutal_sql.runtime.operators.group_sizes import (
    group_by_items,
    is_one_row_per_group,
    reached_to_one,
)
from brutal_sql.runtime.operators.partition_columns import choose_partition
from brutal_sql.runtime.operators.sql_clauses import joined_tables
from brutal_sql.runtime.operators.test_partition_columns import CUSTOMER_ORDERS
from brutal_sql.runtime.operators.test_top_n_per_group import group_parameters
from brutal_sql.runtime.operators.test_where import (
    COUNT_BY_CUSTOMER,
    CUSTOMER_ATTRIBUTES,
    ORDERS_NODE,
    orders_candidate,
)

PLACED = "orders_customer_id_fkey"


def edged_graph() -> Graph:
    """Return orders -> customer with the forward and backward edge."""
    forward = Edge("customer_id", "customer", "id", "placed by", EdgeType.FORWARD)
    backward = Edge("id", "orders", "customer_id", "placed", EdgeType.BACKWARD)
    orders = dataclasses.replace(
        ORDERS_NODE, edges=[dataclasses.replace(forward, edge_id=PLACED)]
    )
    customer = EntityNode(
        "customer",
        CUSTOMER_ATTRIBUTES,
        edges=[dataclasses.replace(backward, edge_id=PLACED)],
        primary_key=("id",),
    )
    return Graph("shop", [orders, customer])


GRAPH = edged_graph()
CUSTOMER_GROUPS = Candidate(
    candidate_id="customer+orders[]/g9/r:customer",
    sentence="customer, number of orders, by name and id.",
    sql_template='SELECT "customer"."name", "customer"."id", COUNT(DISTINCT '
    '"orders"."id") AS "count_orders"\nFROM "shop"."customer" AS "customer"\n'
    'JOIN "shop"."orders" AS "orders" ON "orders"."customer_id" = "customer"."id"'
    '\nGROUP BY "customer"."name", "customer"."id"',
    slots=(),
    tree_key="customer+orders[]",
    shape_id="customer+orders[]/g9",
    output_columns=("customer.name", "customer.id", "count_orders"),
)


def one_row(candidate: Candidate, word: str) -> bool:
    """Return is_one_row_per_group for the partition the word names."""
    partition = choose_partition(GRAPH, candidate, word)
    return is_one_row_per_group(GRAPH, candidate, partition.item)


def test_group_by_a_key_and_its_own_columns_is_one_row() -> None:
    assert one_row(CUSTOMER_GROUPS, "customer")


def test_group_by_the_partition_alone_is_one_row() -> None:
    assert one_row(COUNT_BY_CUSTOMER, "customer")


def test_group_by_a_key_and_a_many_side_column_is_not_one_row() -> None:
    sql = CUSTOMER_GROUPS.sql_template.replace(
        'GROUP BY "customer"."name"', 'GROUP BY "orders"."status"'
    ).replace('SELECT "customer"."name"', 'SELECT "orders"."status"')
    wider = dataclasses.replace(
        CUSTOMER_GROUPS,
        sql_template=sql,
        output_columns=("orders.status",) + CUSTOMER_GROUPS.output_columns[1:],
    )
    assert not one_row(wider, "customer")


def test_plain_join_by_the_many_side_key_is_one_row() -> None:
    assert one_row(CUSTOMER_ORDERS, "orders")


def test_plain_join_by_the_one_side_key_is_not_one_row() -> None:
    assert not one_row(CUSTOMER_ORDERS, "customer")


def test_lone_table_by_its_key_is_one_row_but_not_by_a_foreign_key() -> None:
    orders = orders_candidate("id", "customer_id", "ordered_at")
    assert one_row(orders, "order")
    assert not one_row(orders, "customer")


def test_reached_to_one_follows_forward_edges_only() -> None:
    assert reached_to_one(GRAPH, "orders", {"orders", "customer"}) == {
        "orders",
        "customer",
    }
    assert reached_to_one(GRAPH, "customer", {"orders", "customer"}) == {"customer"}
    assert reached_to_one(GRAPH, "orders", {"orders"}) == {"orders"}
    assert reached_to_one(GRAPH, "unknown", {"orders"}) == {"unknown"}


def test_group_by_items_reads_the_outer_group_by() -> None:
    assert group_by_items(CUSTOMER_GROUPS.sql_template) == [
        '"customer"."name"',
        '"customer"."id"',
    ]
    assert group_by_items(CUSTOMER_ORDERS.sql_template) == []


def test_joined_tables_reads_outer_from_and_join_lines() -> None:
    sql = (
        'SELECT 1\nFROM "s"."customer" AS "customer"\n'
        'LEFT JOIN (SELECT 1 FROM "s"."x" AS "inner") AS "summary" ON true\n'
        'JOIN "s"."orders" AS "orders" ON true\n'
        'WHERE EXISTS (SELECT 1 FROM "s"."y" AS "y")'
    )
    assert joined_tables(sql) == {"customer", "summary", "orders"}
    assert joined_tables("SELECT 1") == set()


@pytest.mark.parametrize("sql", [None, 3])
def test_joined_tables_of_a_non_string_raises(sql: object) -> None:
    with pytest.raises(OperatorError, match="string"):
        joined_tables(sql)


def test_operator_refuses_one_row_groups_and_ranks_real_ones() -> None:
    operator = TopNPerGroupOperator(GRAPH)
    per_customer = group_parameters("latest 2 orders per customer")
    assert operator.applies_to(CUSTOMER_ORDERS, per_customer)
    per_order = group_parameters("latest 1 customer per order")
    assert not operator.applies_to(CUSTOMER_ORDERS, per_order)
    by_name = group_parameters("top 1 name by number of orders per customer")
    assert not operator.applies_to(CUSTOMER_GROUPS, by_name)
