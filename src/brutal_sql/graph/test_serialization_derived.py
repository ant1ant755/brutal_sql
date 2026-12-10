"""Tests that derived nodes survive graph JSON serialization (no database)."""

import json
from typing import Any

import pytest

from brutal_sql.graph import (
    DerivedSource,
    Graph,
    GraphError,
    build_derived_node,
    graph_from_dict,
    graph_to_dict,
)
from brutal_sql.graph.test_derived_node import shop_graph


def shop_with_derived_nodes() -> Graph:
    graph = shop_graph()
    graph.add_node(build_derived_node(graph, "orders", "customer_id", max_aggs=1))
    graph.add_node(
        build_derived_node(
            graph,
            "orders",
            "customer_id",
            max_aggs=2,
            agg_columns=["total_amount", "discount"],
            count=False,
        )
    )
    return graph


def derived_dict() -> dict[str, Any]:
    return graph_to_dict(shop_with_derived_nodes())


def find_node(data: dict[str, Any], name: str) -> dict[str, Any]:
    return next(node for node in data["nodes"] if node["name"] == name)


def test_derived_nodes_round_trip_through_json() -> None:
    graph = shop_with_derived_nodes()
    restored = Graph.from_json(graph.to_json())
    assert [node.name for node in restored.nodes] == [n.name for n in graph.nodes]
    for name in ("orders_by_customer", "orders_by_customer__total_amount__discount"):
        assert restored.get_node(name) == graph.get_node(name)
        assert restored.get_node(name).is_derived
    assert restored.get_node("orders").derived_from is None


def test_derived_dict_is_plain_json_data() -> None:
    data = derived_dict()
    assert json.loads(json.dumps(data)) == data
    assert find_node(data, "orders")["derived_from"] is None
    assert find_node(data, "orders_by_customer")["derived_from"] == {
        "source_table": "orders",
        "key_column": "customer_id",
        "count_column": "id",
        "agg_columns": [],
    }


def test_node_without_derived_key_loads_as_ordinary_node() -> None:
    data = graph_to_dict(shop_graph())
    for node in data["nodes"]:
        del node["derived_from"]
    restored = graph_from_dict(data)
    assert all(node.derived_from is None for node in restored.nodes)


def test_derived_node_whose_source_is_missing_is_rejected() -> None:
    data = derived_dict()
    node = find_node(data, "orders_by_customer")
    node["derived_from"]["source_table"] = "nowhere"
    node["attributes"][1]["name"] = "count_nowhere"
    with pytest.raises(GraphError, match="nowhere"):
        graph_from_dict(data)


def test_derived_node_with_non_list_agg_columns_is_rejected() -> None:
    data = derived_dict()
    find_node(data, "orders_by_customer")["derived_from"]["agg_columns"] = "total"
    with pytest.raises(GraphError, match="agg_columns must be a list"):
        graph_from_dict(data)


def test_derived_node_missing_a_definition_key_is_rejected() -> None:
    data = derived_dict()
    del find_node(data, "orders_by_customer")["derived_from"]["key_column"]
    with pytest.raises(GraphError, match="malformed graph data"):
        graph_from_dict(data)


def test_derived_node_with_a_non_key_column_is_rejected_on_load() -> None:
    data = derived_dict()
    node = find_node(data, "orders_by_customer")
    node["derived_from"]["key_column"] = "ordered_at"
    node["attributes"][0]["name"] = "ordered_at"
    node["primary_key"] = ["ordered_at"]
    with pytest.raises(GraphError, match="not a one-column foreign key"):
        graph_from_dict(data)


def test_definition_survives_json_unchanged() -> None:
    restored = Graph.from_json(shop_with_derived_nodes().to_json())
    node = restored.get_node("orders_by_customer__total_amount__discount")
    assert node.derived_from == DerivedSource(
        "orders", "customer_id", None, ("total_amount", "discount")
    )


def test_derived_column_with_an_edited_role_is_rejected_on_load() -> None:
    data = derived_dict()
    find_node(data, "orders_by_customer")["attributes"][1]["role"] = "category"
    with pytest.raises(GraphError, match="needs role 'measure'"):
        graph_from_dict(data)


def test_derived_key_with_an_edited_role_is_rejected_on_load() -> None:
    data = derived_dict()
    find_node(data, "orders_by_customer")["attributes"][0]["role"] = None
    with pytest.raises(GraphError, match="needs role 'key'"):
        graph_from_dict(data)


def test_derived_node_with_an_edited_primary_key_is_rejected_on_load() -> None:
    data = derived_dict()
    find_node(data, "orders_by_customer")["primary_key"] = []
    with pytest.raises(GraphError, match="primary key must be"):
        graph_from_dict(data)
