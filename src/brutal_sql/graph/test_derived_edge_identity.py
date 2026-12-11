"""Derived edges carry the node's own edge_id and are NOT NULL (no database)."""

import json

import pytest

from brutal_sql.graph import (
    EntityAttribute,
    EntityNode,
    Graph,
    GraphError,
    add_derived_node_edges,
    build_derived_node,
    derived_key_target,
)
from brutal_sql.graph.derived_edges import require_derived_edge
from brutal_sql.graph.test_derived_edges import (
    ORDERS_BY_CUSTOMER_ID,
    extended_shop,
    unattached_orders_by_customer,
)


def tampered_json(table: str, **changes: object) -> str:
    """extended_shop JSON with the orders_by_customer edge on table changed."""
    data = json.loads(extended_shop().to_json())
    node = next(n for n in data["nodes"] if n["name"] == table)
    edge = next(e for e in node["edges"] if e["edge_id"] == ORDERS_BY_CUSTOMER_ID)
    edge.update(changes)
    return json.dumps(data)


@pytest.mark.parametrize("table", ["orders_by_customer", "customer"])
def test_json_with_a_wrong_derived_edge_id_is_rejected(table: str) -> None:
    text = tampered_json(table, edge_id="orders_customer_fk_x")
    with pytest.raises(GraphError, match="must have edge_id"):
        Graph.from_json(text)


@pytest.mark.parametrize("table", ["orders_by_customer", "customer"])
def test_json_with_a_nullable_derived_edge_is_rejected(table: str) -> None:
    with pytest.raises(GraphError, match="cannot be nullable"):
        Graph.from_json(tampered_json(table, nullable=True))


def test_json_with_the_right_edge_id_and_not_null_loads() -> None:
    graph = Graph.from_json(tampered_json("customer", verb_label="has summary"))
    edge = graph.get_node("orders_by_customer").edges[0]
    assert (edge.edge_id, edge.nullable) == (ORDERS_BY_CUSTOMER_ID, False)


def test_a_key_edge_with_another_edge_id_is_rejected() -> None:
    graph = unattached_orders_by_customer()
    with pytest.raises(GraphError, match="must have edge_id"):
        graph.add_foreign_key(
            "orders_by_customer", "customer_id", "customer", "id", "a", "b"
        )
    assert graph.get_node("orders_by_customer").edges == []


def test_derived_key_target_without_the_source_foreign_key_raises() -> None:
    graph = unattached_orders_by_customer()
    graph.remove_foreign_key("orders", "customer_id", "customer", "id")
    with pytest.raises(GraphError, match="found 0"):
        derived_key_target(graph, graph.get_node("orders_by_customer"))


def test_derived_key_target_with_two_targets_on_the_key_raises() -> None:
    graph = unattached_orders_by_customer()
    vip = EntityAttribute("id", "id")
    graph.add_node(EntityNode("vip", [vip], primary_key=("id",)))
    graph.add_foreign_key("orders", "customer_id", "vip", "id", "vip of", "has")
    with pytest.raises(GraphError, match="found 2"):
        derived_key_target(graph, graph.get_node("orders_by_customer"))
    with pytest.raises(GraphError, match="found 2"):
        add_derived_node_edges(graph, "orders_by_customer")


def test_require_derived_edge_accepts_the_key_edge_and_rejects_a_second() -> None:
    graph = extended_shop()
    node = graph.get_node("orders_by_customer")
    require_derived_edge(graph, node, node.edges[0], [])
    with pytest.raises(GraphError, match="already has its key edge"):
        require_derived_edge(graph, node, node.edges[0], node.edges)


def test_build_derived_node_alone_still_has_no_edges() -> None:
    graph = unattached_orders_by_customer()
    node = build_derived_node(graph, "orders", "customer_id", max_aggs=2)
    assert node.edges == []
