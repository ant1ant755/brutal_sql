"""Tests that graph JSON keeps column roles."""

import json

import pytest

from brutal_sql.graph import ColumnRole, Graph, GraphError
from brutal_sql.graph.serialization import graph_from_json, graph_to_json
from brutal_sql.graph.test_annotation_roles import make_orders_graph


def test_round_trip_keeps_roles() -> None:
    restored = graph_from_json(graph_to_json(make_orders_graph()))
    assert [a.role for a in restored.get_node("orders").attributes] == [
        ColumnRole.KEY,
        ColumnRole.CATEGORY,
        ColumnRole.CATEGORY,
    ]


def test_json_without_roles_loads_with_none() -> None:
    data = json.loads(graph_to_json(make_orders_graph()))
    for attribute in data["nodes"][0]["attributes"]:
        del attribute["role"]
    graph = Graph.from_json(json.dumps(data))
    assert all(a.role is None for a in graph.get_node("orders").attributes)


def test_an_invalid_role_in_json_names_the_column() -> None:
    data = json.loads(graph_to_json(make_orders_graph()))
    data["nodes"][0]["attributes"][1]["role"] = "blob"
    with pytest.raises(GraphError, match="'orders.status' has invalid role 'blob'"):
        graph_from_json(json.dumps(data))
