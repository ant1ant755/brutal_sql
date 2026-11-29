"""Tests for the aggregation SQL template and fill_agg_slots (no database)."""

import dataclasses

import pytest

from brutal_sql.graph import (
    AggregationShape,
    AggSlot,
    CountItem,
    Graph,
    JoinTree,
    TreeEdge,
)
from brutal_sql.graph.test_aggregation_shape import make_roled_graph
from brutal_sql.graph.test_join_tree import ORDERS_CUSTOMER
from brutal_sql.sql import (
    SqlBuildError,
    build_aggregation_sql,
    build_join_sql,
    fill_agg_slots,
)


def keyed_graph() -> Graph:
    """The roled shop graph with id as every table's primary key."""
    graph = make_roled_graph()
    nodes = [dataclasses.replace(node, primary_key=("id",)) for node in graph.nodes]
    return Graph(graph.schema_name, nodes)


def orders_customers(graph: Graph) -> JoinTree:
    edge = TreeEdge(ORDERS_CUSTOMER, "orders", "customers")
    return JoinTree("orders", ("orders", "customers"), (edge,), graph=graph)


def test_group_slot_and_count_in_select_order() -> None:
    graph = keyed_graph()
    tree = orders_customers(graph)
    shape = AggregationShape(
        tree,
        (("customers", "name"),),
        (AggSlot("agg1", "orders", "billing_amount"),),
        (CountItem("orders", "id"),),
        graph=graph,
    )
    sql = build_aggregation_sql(graph, shape)
    from_lines = build_join_sql(graph, tree).split("\n")[1:]
    assert sql.split("\n") == [
        'SELECT "customers"."name", {agg1}("orders"."billing_amount") AS "agg1", '
        'COUNT(DISTINCT "orders"."id") AS "count_orders"',
        *from_lines,
        'GROUP BY "customers"."name"',
    ]


def test_no_group_column_means_no_group_by() -> None:
    graph = keyed_graph()
    tree = orders_customers(graph)
    shape = AggregationShape(tree, (), (), (CountItem("orders", "id"),), graph=graph)
    sql = build_aggregation_sql(graph, shape)
    assert "GROUP BY" not in sql
    assert sql.startswith('SELECT COUNT(DISTINCT "orders"."id") AS "count_orders"\n')


def test_a_row_count_uses_count_star() -> None:
    graph = keyed_graph()
    tree = orders_customers(graph)
    shape = AggregationShape(tree, (), (), (CountItem("orders"),), graph=graph)
    assert build_aggregation_sql(graph, shape).startswith(
        'SELECT COUNT(*) AS "count_orders_rows"\n'
    )


def test_a_non_shape_is_rejected() -> None:
    graph = keyed_graph()
    with pytest.raises(SqlBuildError, match="not an AggregationShape"):
        build_aggregation_sql(graph, orders_customers(graph))  # type: ignore


@pytest.mark.parametrize("function", ["SUM", "AVG", "MIN", "MAX"])
def test_fill_puts_the_function_in_every_slot(function: str) -> None:
    template = 'SELECT {agg1}("t"."a") AS "agg1", {agg2}("t"."b") AS "agg2"'
    filled = fill_agg_slots(template, {"agg1": function, "agg2": "SUM"})
    assert filled == f'SELECT {function}("t"."a") AS "agg1", SUM("t"."b") AS "agg2"'


def test_fill_with_no_slots_and_no_functions_keeps_the_text() -> None:
    assert fill_agg_slots("SELECT 1", {}) == "SELECT 1"


@pytest.mark.parametrize(
    "function", ["DROP", "sum", "COUNT", "SUM(x); DROP TABLE t; --", "", None]
)
def test_fill_rejects_any_other_function(function: object) -> None:
    with pytest.raises(SqlBuildError, match="must be one of SUM, AVG, MIN, MAX"):
        fill_agg_slots("SELECT {agg1}(x)", {"agg1": function})  # type: ignore


def test_fill_rejects_a_missing_slot() -> None:
    with pytest.raises(SqlBuildError, match="no function for slot"):
        fill_agg_slots("SELECT {agg1}(x), {agg2}(y)", {"agg1": "SUM"})


def test_fill_rejects_a_slot_the_template_lacks() -> None:
    with pytest.raises(SqlBuildError, match="template has no slot"):
        fill_agg_slots("SELECT {agg1}(x)", {"agg1": "SUM", "agg3": "MAX"})


class LookalikeSum(str):
    """A str subclass that claims to equal SUM, to try to sneak text in."""

    def __eq__(self, other: object) -> bool:
        return other == "SUM"

    def __hash__(self) -> int:
        return hash("SUM")


@pytest.mark.parametrize(
    "function", [LookalikeSum("1); DROP TABLE t; --"), ["SUM"], b"SUM"]
)
def test_fill_rejects_anything_but_a_plain_string(function: object) -> None:
    with pytest.raises(SqlBuildError, match="must be one of SUM, AVG, MIN, MAX"):
        fill_agg_slots("SELECT {agg1}(x)", {"agg1": function})  # type: ignore


def test_a_name_that_looks_like_a_slot_is_rejected() -> None:
    graph = keyed_graph()
    nodes = [
        (
            dataclasses.replace(
                node,
                attributes=[
                    dataclasses.replace(a, name="{agg1}") if a.name == "name" else a
                    for a in node.attributes
                ],
            )
            if node.name == "customers"
            else node
        )
        for node in graph.nodes
    ]
    graph = Graph(graph.schema_name, nodes)
    tree = orders_customers(graph)
    shape = AggregationShape(tree, (("customers", "{agg1}"),), (), (), graph=graph)
    with pytest.raises(SqlBuildError, match="contains slot text"):
        build_aggregation_sql(graph, shape)
