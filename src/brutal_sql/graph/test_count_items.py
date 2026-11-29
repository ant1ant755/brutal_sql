"""Tests for COUNT candidates and the max_aggs cap on items (no database)."""

import dataclasses

import pytest

from brutal_sql.graph import (
    AggregationShape,
    ColumnRole,
    CountItem,
    EntityAttribute,
    EntityNode,
    Graph,
    GraphError,
    JoinTree,
    JoinTreeError,
    JoinType,
    TreeEdge,
    aggregate_item_sets,
    count_item_sets,
    count_items,
    find_spanning_trees,
)
from brutal_sql.graph.test_aggregation_shape import make_roled_graph
from brutal_sql.graph.test_join_tree import ORDERS_CUSTOMER


def keyed_graph() -> Graph:
    """The roled shop graph with id as every table's primary key."""
    graph = make_roled_graph()
    nodes = [dataclasses.replace(node, primary_key=("id",)) for node in graph.nodes]
    return Graph(graph.schema_name, nodes)


def customer_orders(graph: Graph) -> JoinTree:
    return find_spanning_trees(graph, ["customers", "orders"])[0]


def test_one_distinct_key_count_per_output_table() -> None:
    graph = keyed_graph()
    assert count_items(graph, customer_orders(graph)) == [
        CountItem("customers", "id"),
        CountItem("orders", "id"),
    ]


@pytest.mark.parametrize("join_type", [JoinType.ANTI, JoinType.SEMI])
def test_no_count_inside_an_anti_or_semi_branch(join_type: JoinType) -> None:
    graph = keyed_graph()
    edge = TreeEdge(ORDERS_CUSTOMER, "customers", "orders", join_type, wrapped=True)
    tree = JoinTree("customers", ("customers", "orders"), (edge,), graph=graph)
    assert count_items(graph, tree) == [CountItem("customers", "id")]


def test_tables_without_a_single_column_key_get_no_count() -> None:
    attributes = [EntityAttribute(c, c, ColumnRole.KEY) for c in ("a", "b")]
    graph = Graph(
        "s",
        [
            EntityNode("pair", attributes, primary_key=("a", "b")),
            EntityNode("loose", [EntityAttribute("x", "x", ColumnRole.CATEGORY)]),
        ],
    )
    for table in ("pair", "loose"):
        tree = JoinTree(table, (table,), (), graph=graph)
        assert count_items(graph, tree) == []


def test_count_item_sets_by_size() -> None:
    graph = keyed_graph()
    sets = count_item_sets(graph, customer_orders(graph), 2)
    assert [len(chosen) for chosen in sets] == [0, 1, 1, 2]


def test_max_aggs_caps_slots_and_counts_together() -> None:
    graph = keyed_graph()
    tree = customer_orders(graph)
    pairs = aggregate_item_sets(graph, tree, 2)
    assert pairs[0] == ((), ())
    assert all(len(slots) + len(counts) <= 2 for slots, counts in pairs)
    # measures: customers.age, orders.billing_amount; counts: customers, orders
    assert len(pairs) == 1 + 4 + 6
    assert [len(s) + len(c) for s, c in pairs] == sorted(
        len(s) + len(c) for s, c in pairs
    )


def test_every_pair_builds_a_valid_shape_with_a_group() -> None:
    graph = keyed_graph()
    tree = customer_orders(graph)
    for slots, counts in aggregate_item_sets(graph, tree, 2):
        assert AggregationShape(
            tree, (("customers", "name"),), slots, counts, graph=graph
        )


def test_a_count_as_a_single_total_is_valid() -> None:
    graph = keyed_graph()
    tree = customer_orders(graph)
    assert AggregationShape(tree, (), (), (CountItem("orders", "id"),), graph=graph)


@pytest.mark.parametrize("cap", [-1, 1.5, "2", None, True])
def test_a_bad_max_aggs_is_rejected(cap: object) -> None:
    graph = keyed_graph()
    for function in (count_item_sets, aggregate_item_sets):
        with pytest.raises(GraphError, match="max_aggs must be an integer"):
            function(graph, customer_orders(graph), cap)  # type: ignore[arg-type]


def test_a_non_tree_is_rejected() -> None:
    with pytest.raises(JoinTreeError, match="not a JoinTree"):
        count_items(keyed_graph(), "orders")  # type: ignore[arg-type]


def test_a_primary_key_must_name_attributes() -> None:
    with pytest.raises(GraphError, match="primary key column 'nope'"):
        EntityNode("t", [EntityAttribute("id", "id")], primary_key=("nope",))
    with pytest.raises(GraphError, match="repeats a primary key column"):
        EntityNode("t", [EntityAttribute("id", "id")], primary_key=("id", "id"))
