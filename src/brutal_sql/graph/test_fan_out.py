"""Tests for the fan-out check (no database)."""

import dataclasses

import pytest

from brutal_sql.graph import (
    Graph,
    GraphError,
    JoinTree,
    JoinTreeError,
    JoinType,
    TreeEdge,
    aggregate_item_sets,
    fan_out_safe_item_sets,
    referenced_table,
    repeated_tables,
)
from brutal_sql.graph.test_aggregation_shape import make_roled_graph
from brutal_sql.graph.test_join_tree import ITEMS_ORDER, ITEMS_PRODUCT, ORDERS_CUSTOMER


def keyed_graph() -> Graph:
    """The roled shop graph with id as every table's primary key."""
    graph = make_roled_graph()
    nodes = [dataclasses.replace(node, primary_key=("id",)) for node in graph.nodes]
    return Graph(graph.schema_name, nodes)


def tree(graph: Graph, root: str, *edges: TreeEdge) -> JoinTree:
    tables = (root, *(edge.child_table for edge in edges))
    return JoinTree(root, tables, edges, graph=graph)


def test_many_to_one_repeats_only_the_one_side() -> None:
    graph = keyed_graph()
    orders_customer = tree(
        graph, "orders", TreeEdge(ORDERS_CUSTOMER, "orders", "customers")
    )
    # each customer row appears once per order; the orders rows do not repeat
    assert repeated_tables(graph, orders_customer) == ["customers"]


def test_one_to_many_repeats_the_one_side() -> None:
    graph = keyed_graph()
    orders_items = tree(graph, "orders", TreeEdge(ITEMS_ORDER, "orders", "order_items"))
    assert repeated_tables(graph, orders_items) == ["orders"]


def test_a_chain_repeats_every_table_above_the_many_end() -> None:
    graph = keyed_graph()
    chain = tree(
        graph,
        "customers",
        TreeEdge(ORDERS_CUSTOMER, "customers", "orders"),
        TreeEdge(ITEMS_ORDER, "orders", "order_items"),
    )
    assert repeated_tables(graph, chain) == ["customers", "orders"]


def test_every_one_side_of_a_star_is_repeated() -> None:
    graph = keyed_graph()
    both = tree(
        graph,
        "order_items",
        TreeEdge(ITEMS_ORDER, "order_items", "orders"),
        TreeEdge(ITEMS_PRODUCT, "order_items", "products"),
    )
    assert repeated_tables(graph, both) == ["orders", "products"]
    star = tree(
        graph,
        "orders",
        TreeEdge(ORDERS_CUSTOMER, "orders", "customers"),
        TreeEdge(ITEMS_ORDER, "orders", "order_items"),
    )
    assert repeated_tables(graph, star) == ["customers", "orders"]


@pytest.mark.parametrize("join_type", [JoinType.ANTI, JoinType.SEMI])
def test_filter_branches_repeat_nothing(join_type: JoinType) -> None:
    graph = keyed_graph()
    edge = TreeEdge(ORDERS_CUSTOMER, "customers", "orders", join_type, wrapped=True)
    filtered = tree(graph, "customers", edge)
    assert repeated_tables(graph, filtered) == []
    slots = [s for s, _ in fan_out_safe_item_sets(graph, filtered, 1) if s]
    assert [(slot.table, slot.column) for (slot,) in slots] == [("customers", "age")]


def test_a_left_join_repeats_like_an_inner_join() -> None:
    graph = keyed_graph()
    left = tree(
        graph,
        "customers",
        TreeEdge(ORDERS_CUSTOMER, "customers", "orders", JoinType.LEFT),
    )
    assert repeated_tables(graph, left) == ["customers"]


def test_safe_item_sets_drop_slots_on_repeated_tables_but_keep_counts() -> None:
    graph = keyed_graph()
    chain = tree(graph, "customers", TreeEdge(ORDERS_CUSTOMER, "customers", "orders"))
    safe = fan_out_safe_item_sets(graph, chain, 2)
    assert all(slot.table != "customers" for slots, _ in safe for slot in slots)
    assert any(slot.table == "orders" for slots, _ in safe for slot in slots)
    every_count_set = {counts for _, counts in aggregate_item_sets(graph, chain, 2)}
    assert {counts for _, counts in safe} == every_count_set


def test_referenced_table_is_the_one_side_both_ways() -> None:
    graph = keyed_graph()
    assert referenced_table(
        graph, TreeEdge(ORDERS_CUSTOMER, "orders", "customers")
    ) == ("customers")
    assert referenced_table(
        graph, TreeEdge(ORDERS_CUSTOMER, "customers", "orders")
    ) == ("customers")


def test_an_unknown_edge_is_rejected() -> None:
    with pytest.raises(GraphError, match="no edge 'nope' from 'orders'"):
        referenced_table(keyed_graph(), TreeEdge("nope", "orders", "customers"))


def test_a_non_tree_is_rejected() -> None:
    with pytest.raises(JoinTreeError, match="not a JoinTree"):
        repeated_tables(keyed_graph(), "orders")  # type: ignore[arg-type]


@pytest.mark.parametrize("cap", [-1, 1.5, None])
def test_a_bad_max_aggs_is_rejected(cap: object) -> None:
    graph = keyed_graph()
    single = tree(graph, "orders")
    with pytest.raises(GraphError, match="max_aggs must be an integer"):
        fan_out_safe_item_sets(graph, single, cap)  # type: ignore[arg-type]
