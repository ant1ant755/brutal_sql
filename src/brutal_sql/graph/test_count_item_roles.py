"""count_items only counts a primary key whose role is key (no database)."""

import dataclasses

import pytest

from brutal_sql.graph import ColumnRole, CountItem, Graph, JoinTree, count_items
from brutal_sql.graph.annotation_roles import with_roles
from brutal_sql.graph.test_aggregation_shape import make_roled_graph


def graph_with_order_key_role(role: ColumnRole) -> Graph:
    """The roled shop graph, id as every primary key, orders.id given a role."""
    graph = make_roled_graph()
    nodes = [dataclasses.replace(node, primary_key=("id",)) for node in graph.nodes]
    nodes = [
        with_roles(node, {"id": role}) if node.name == "orders" else node
        for node in nodes
    ]
    return Graph(graph.schema_name, nodes)


def test_a_key_role_primary_key_is_counted() -> None:
    graph = graph_with_order_key_role(ColumnRole.KEY)
    tree = JoinTree("orders", ("orders",), (), graph=graph)
    assert count_items(graph, tree) == [CountItem("orders", "id")]


@pytest.mark.parametrize(
    "role", [ColumnRole.CATEGORY, ColumnRole.MEASURE, ColumnRole.DATE, ColumnRole.TEXT]
)
def test_a_primary_key_with_another_role_is_not_counted(role: ColumnRole) -> None:
    graph = graph_with_order_key_role(role)
    tree = JoinTree("orders", ("orders",), (), graph=graph)
    assert count_items(graph, tree) == []
