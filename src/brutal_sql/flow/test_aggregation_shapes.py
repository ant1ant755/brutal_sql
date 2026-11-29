"""Tests for generate_aggregation_shapes on a hand-built graph (no database)."""

import dataclasses

import pytest

from brutal_sql.flow import generate_aggregation_shapes, tree_key_text
from brutal_sql.graph import (
    AggregationShape,
    ColumnRole,
    Graph,
    GraphError,
    JoinTree,
    JoinTreeError,
    TreeEdge,
    repeated_tables,
)
from brutal_sql.graph.annotation_roles import with_roles
from brutal_sql.graph.test_aggregation_shape import make_roled_graph
from brutal_sql.graph.test_join_tree import ITEMS_ORDER, ORDERS_CUSTOMER


def keyed_graph() -> Graph:
    """The roled shop graph with id as every table's primary key."""
    graph = make_roled_graph()
    nodes = [dataclasses.replace(node, primary_key=("id",)) for node in graph.nodes]
    return Graph(graph.schema_name, nodes)


def chain(graph: Graph) -> JoinTree:
    """customers JOIN orders JOIN order_items."""
    edges = (
        TreeEdge(ORDERS_CUSTOMER, "customers", "orders"),
        TreeEdge(ITEMS_ORDER, "orders", "order_items"),
    )
    tables = ("customers", "orders", "order_items")
    return JoinTree("customers", tables, edges, graph=graph)


def test_every_shape_is_valid_and_safe() -> None:
    graph = keyed_graph()
    tree = chain(graph)
    named = generate_aggregation_shapes(graph, tree, 2, 2)
    repeated = set(repeated_tables(graph, tree))
    assert named
    for item in named:
        shape = item.shape
        assert isinstance(shape, AggregationShape)
        assert not {slot.table for slot in shape.agg_slots} & repeated
        assert shape.group_columns or shape.agg_slots or shape.count_items
        assert len(shape.agg_slots) + len(shape.count_items) <= 2
        counted = {(c.table, c.key_column) for c in shape.count_items}
        assert not counted & set(shape.group_columns)


def test_ids_are_numbered_per_tree_and_stable() -> None:
    graph = keyed_graph()
    tree = chain(graph)
    first = generate_aggregation_shapes(graph, tree, 1, 1)
    again = generate_aggregation_shapes(keyed_graph(), chain(keyed_graph()), 1, 1)
    key = tree_key_text(tree)
    assert [item.shape_id for item in first] == [
        f"{key}/g{n}" for n in range(1, len(first) + 1)
    ]
    assert [item.shape_id for item in again] == [item.shape_id for item in first]
    assert [item.shape for item in again] == [item.shape for item in first]


def test_trees_giving_the_same_query_share_a_key() -> None:
    graph = keyed_graph()
    tables = ("customers", "orders")
    one = JoinTree(
        "customers",
        tables,
        (TreeEdge(ORDERS_CUSTOMER, "customers", "orders"),),
        graph=graph,
    )
    other = JoinTree(
        "orders",
        tables[::-1],
        (TreeEdge(ORDERS_CUSTOMER, "orders", "customers"),),
        graph=graph,
    )
    assert tree_key_text(one) == tree_key_text(other)
    assert tree_key_text(one).startswith("customers+orders[")


def test_zero_caps_give_only_group_shapes_or_nothing() -> None:
    graph = keyed_graph()
    tree = chain(graph)
    assert generate_aggregation_shapes(graph, tree, 0, 0) == []
    groups_only = generate_aggregation_shapes(graph, tree, 1, 0)
    assert groups_only
    assert all(len(item.shape.group_columns) == 1 for item in groups_only)
    assert all(not item.shape.agg_slots for item in groups_only)


@pytest.mark.parametrize(("max_groupby", "max_aggs"), [(-1, 1), (1, -1), (1.5, 1)])
def test_bad_caps_are_rejected(max_groupby: object, max_aggs: object) -> None:
    graph = keyed_graph()
    with pytest.raises(GraphError, match="must be an integer"):
        generate_aggregation_shapes(
            graph, chain(graph), max_groupby, max_aggs  # type: ignore[arg-type]
        )


def test_a_non_tree_is_rejected() -> None:
    with pytest.raises(JoinTreeError, match="not a JoinTree"):
        generate_aggregation_shapes(keyed_graph(), "orders", 1, 1)  # type: ignore


def test_tree_key_text_rejects_a_non_tree() -> None:
    with pytest.raises(JoinTreeError, match="not a JoinTree"):
        tree_key_text("orders")  # type: ignore[arg-type]


@pytest.mark.parametrize("role", [ColumnRole.CATEGORY, ColumnRole.MEASURE])
def test_a_primary_key_annotated_with_another_role_is_not_counted(
    role: ColumnRole,
) -> None:
    graph = keyed_graph()
    nodes = [
        with_roles(node, {"id": role}) if node.name == "customers" else node
        for node in graph.nodes
    ]
    graph = Graph(graph.schema_name, nodes)
    named = generate_aggregation_shapes(graph, chain(graph), 1, 2)
    assert named
    counted = {item.table for n in named for item in n.shape.count_items}
    assert counted == {"orders", "order_items"}
