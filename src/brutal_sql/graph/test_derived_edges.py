"""Tests for the edges between derived nodes and their key's table (no database)."""

import json

import pytest

from brutal_sql.graph import (
    Edge,
    EdgeType,
    Graph,
    GraphError,
    NodeNotFoundError,
    add_derived_node_edges,
    build_derived_node,
    derived_edge_id,
    derived_key_target,
    generate_derived_nodes,
)
from brutal_sql.graph.test_derived_nodes import shop_graph

ORDERS_BY_CUSTOMER_ID = "orders_by_customer(customer_id)->customer(id)"


def extended_shop() -> Graph:
    return generate_derived_nodes(shop_graph(), 1)


def edges_into(graph: Graph, table: str) -> list[tuple[str, Edge]]:
    """(node name, edge) of every edge in graph that points at table."""
    return [
        (node.name, edge)
        for node in graph.nodes
        for edge in node.edges
        if edge.target_table == table
    ]


def unattached_orders_by_customer() -> Graph:
    """shop_graph with orders_by_customer added but no edges for it yet."""
    graph = shop_graph()
    node = build_derived_node(graph, "orders", "customer_id", max_aggs=1)
    graph.add_node(node)
    return graph


def test_each_derived_node_has_one_forward_and_one_backward_edge() -> None:
    graph = extended_shop()
    derived = [node for node in graph.nodes if node.is_derived]
    assert len(derived) == 4
    for node in derived:
        key_table, _ = derived_key_target(graph, node)
        assert [edge.edge_type for edge in node.edges] == [EdgeType.FORWARD]
        assert node.edges[0].target_table == key_table
        incoming = edges_into(graph, node.name)
        assert [name for name, _ in incoming] == [key_table]
        assert incoming[0][1].edge_type is EdgeType.BACKWARD
        assert incoming[0][1].edge_id == node.edges[0].edge_id


def test_orders_by_customer_joins_customer_id_on_its_own_edge_id() -> None:
    graph = extended_shop()
    forward = graph.get_node("orders_by_customer").edges[0]
    assert forward.column_pairs == (("customer_id", "id"),)
    assert forward.edge_id == ORDERS_BY_CUSTOMER_ID
    assert forward.nullable is False
    backward = graph.get_node("customer").find_edge(
        EdgeType.BACKWARD, "id", "orders_by_customer", "customer_id"
    )
    assert (backward.edge_id, backward.nullable) == (ORDERS_BY_CUSTOMER_ID, False)


def test_derived_key_target_and_edge_id_follow_the_source_foreign_key() -> None:
    graph = extended_shop()
    lines_by_order = graph.get_node("lines_by_order__qty")
    assert derived_key_target(graph, lines_by_order) == ("orders", "id")
    assert derived_edge_id(graph, lines_by_order) == (
        "lines_by_order__qty(order_id)->orders(id)"
    )


def test_derived_key_target_rejects_a_plain_table() -> None:
    graph = shop_graph()
    with pytest.raises(GraphError, match="not a derived node"):
        derived_key_target(graph, graph.get_node("orders"))
    with pytest.raises(GraphError, match="not a derived node"):
        derived_edge_id(graph, graph.get_node("customer"))


def test_add_derived_node_edges_returns_both_edges() -> None:
    graph = unattached_orders_by_customer()
    forward, backward = add_derived_node_edges(graph, "orders_by_customer")
    assert graph.get_node("orders_by_customer").edges == [forward]
    assert backward in graph.get_node("customer").edges
    assert (forward.target_table, backward.target_table) == (
        "customer",
        "orders_by_customer",
    )


def test_add_derived_node_edges_rejects_unknown_plain_and_repeated_nodes() -> None:
    graph = unattached_orders_by_customer()
    with pytest.raises(NodeNotFoundError):
        add_derived_node_edges(graph, "no_such_node")
    with pytest.raises(GraphError, match="not a derived node"):
        add_derived_node_edges(graph, "orders")
    add_derived_node_edges(graph, "orders_by_customer")
    with pytest.raises(GraphError):
        add_derived_node_edges(graph, "orders_by_customer")


def test_a_derived_node_cannot_join_another_table() -> None:
    graph = unattached_orders_by_customer()
    with pytest.raises(GraphError, match="joins only customer.id"):
        graph.add_foreign_key(
            "orders_by_customer", "customer_id", "orders", "id", "to", "from"
        )
    assert graph.get_node("orders_by_customer").edges == []
    assert edges_into(graph, "orders_by_customer") == []


def test_no_other_table_can_point_at_a_derived_node() -> None:
    graph = unattached_orders_by_customer()
    with pytest.raises(GraphError):
        graph.add_foreign_key(
            "orders", "customer_id", "orders_by_customer", "customer_id", "a", "b"
        )
    assert edges_into(graph, "orders_by_customer") == []


def test_a_derived_node_gets_only_one_key_edge() -> None:
    graph = extended_shop()
    with pytest.raises(GraphError, match="already has its key edge"):
        graph.add_foreign_key(
            "orders_by_customer",
            "customer_id",
            "customer",
            "id",
            "other",
            "verbs",
            edge_id=ORDERS_BY_CUSTOMER_ID,
        )
    assert len(graph.get_node("orders_by_customer").edges) == 1


def test_extended_graph_survives_the_json_round_trip() -> None:
    graph = extended_shop()
    assert Graph.from_json(graph.to_json()).to_json() == graph.to_json()


def test_json_with_a_derived_edge_to_another_table_is_rejected() -> None:
    data = json.loads(extended_shop().to_json())
    node = next(n for n in data["nodes"] if n["name"] == "orders_by_customer")
    node["edges"][0]["target_table"] = "orders"
    with pytest.raises(GraphError, match="joins only customer.id"):
        Graph.from_json(json.dumps(data))


def test_json_with_two_back_edges_to_a_derived_node_is_rejected() -> None:
    data = json.loads(extended_shop().to_json())
    customer = next(n for n in data["nodes"] if n["name"] == "customer")
    back = next(e for e in customer["edges"] if e["edge_id"] == ORDERS_BY_CUSTOMER_ID)
    customer["edges"].append({**back, "verb_label": "also summarised by"})
    with pytest.raises(GraphError, match="already joins derived node"):
        Graph.from_json(json.dumps(data))
