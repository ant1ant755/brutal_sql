"""Definition of done for ANT-81 on joins_shop: derived node edges and join rules.

Never skipped: start the database with `docker compose up -d`.
"""

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import fetch_schema_graph
from brutal_sql.graph import (
    EdgeType,
    Graph,
    JoinTree,
    TreeEdge,
    derived_edge_id,
    derived_key_target,
    generate_derived_nodes,
    is_tree_edge_outer_eligible,
    repeated_tables,
)

pytestmark = pytest.mark.postgres


def extended_shop(settings: ConnectionSettings) -> Graph:
    return generate_derived_nodes(fetch_schema_graph(settings), 1)


def back_edges(graph: Graph, derived: str) -> list[tuple[str, EdgeType]]:
    return [
        (node.name, edge.edge_type)
        for node in graph.nodes
        for edge in node.edges
        if edge.target_table == derived
    ]


def test_every_derived_node_has_one_edge_each_way_to_its_key_table(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = extended_shop(joins_shop_schema)
    derived = [node for node in graph.nodes if node.is_derived]
    assert len(derived) == 8
    for node in derived:
        key_table, _ = derived_key_target(graph, node)
        assert [(e.edge_type, e.target_table) for e in node.edges] == [
            (EdgeType.FORWARD, key_table)
        ]
        assert back_edges(graph, node.name) == [(key_table, EdgeType.BACKWARD)]


def test_customer_and_orders_by_customer_outer_eligibility(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = extended_shop(joins_shop_schema)
    edge_id = derived_edge_id(graph, graph.get_node("orders_by_customer"))
    assert edge_id == "orders_by_customer(customer_id)->customer(id)"
    into = TreeEdge(edge_id, "customer", "orders_by_customer")
    back = TreeEdge(edge_id, "orders_by_customer", "customer")
    assert is_tree_edge_outer_eligible(graph, into)
    assert not is_tree_edge_outer_eligible(graph, back)


def test_customer_join_orders_by_customer_repeats_no_table(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = extended_shop(joins_shop_schema)
    edge_id = derived_edge_id(graph, graph.get_node("orders_by_customer"))
    for root, child in [
        ("customer", "orders_by_customer"),
        ("orders_by_customer", "customer"),
    ]:
        edge = TreeEdge(edge_id, root, child)
        tree = JoinTree(root, (root, child), (edge,), graph=graph)
        assert repeated_tables(graph, tree) == []
