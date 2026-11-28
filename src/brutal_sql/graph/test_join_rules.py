"""Tests for the LEFT/ANTI/SEMI eligibility rule (no database)."""

import pytest

from brutal_sql.graph import (
    Edge,
    EdgeType,
    Graph,
    JoinTreeError,
    NodeNotFoundError,
    TreeEdge,
    is_outer_eligible,
    is_tree_edge_outer_eligible,
)
from brutal_sql.graph.test_mirror_join_trees import MANAGER_KEY, make_staff_graph
from brutal_sql.graph.test_schema_graph import make_unlinked_graph


def make_shop_graph() -> Graph:
    """orders.customer_id NOT NULL, order_items.product_id NOT NULL, and a
    nullable customers.last_order_id -> orders.id."""
    graph = make_unlinked_graph()
    for source, column, target, edge_id, nullable in [
        ("orders", "customer_id", "customers", "orders_customer_fkey", False),
        ("order_items", "product_id", "products", "items_product_fkey", False),
        ("customers", "last_order_id", "orders", "customers_last_fkey", True),
    ]:
        graph.add_foreign_key(
            source, column, target, "id", "a", "b", edge_id=edge_id, nullable=nullable
        )
    return graph


def edge_from(graph: Graph, parent: str, edge_id: str) -> Edge:
    """Return the edge with edge_id that starts at parent."""
    return next(e for e in graph.get_node(parent).edges if e.edge_id == edge_id)


@pytest.mark.parametrize(
    "parent, edge_id, eligible",
    [
        ("customers", "orders_customer_fkey", True),  # referenced side
        ("orders", "customers_last_fkey", True),  # referenced side
        ("customers", "customers_last_fkey", True),  # nullable foreign key
        ("orders", "orders_customer_fkey", False),  # NOT NULL foreign key
        ("order_items", "items_product_fkey", False),  # NOT NULL foreign key
        ("products", "items_product_fkey", True),  # referenced side
    ],
)
def test_rule_on_the_shop_graph(parent: str, edge_id: str, eligible: bool) -> None:
    graph = make_shop_graph()
    assert (
        is_outer_eligible(graph, parent, edge_from(graph, parent, edge_id)) is eligible
    )


def test_employee_to_managers_over_a_nullable_key_is_eligible() -> None:
    graph = make_staff_graph()
    edge = edge_from(graph, "employee", MANAGER_KEY)
    assert edge.edge_type == EdgeType.FORWARD and edge.nullable
    assert is_outer_eligible(graph, "employee", edge) is True


def test_mirror_walked_back_to_its_physical_table_is_never_eligible() -> None:
    graph = make_staff_graph()
    edge = edge_from(graph, "managers", MANAGER_KEY)
    assert edge.edge_type == EdgeType.BACKWARD
    assert is_outer_eligible(graph, "managers", edge) is False


def test_edge_that_does_not_start_at_the_parent_raises() -> None:
    graph = make_shop_graph()
    edge = edge_from(graph, "orders", "orders_customer_fkey")
    with pytest.raises(JoinTreeError, match="does not start at 'products'"):
        is_outer_eligible(graph, "products", edge)


def test_unknown_parent_raises() -> None:
    graph = make_shop_graph()
    edge = edge_from(graph, "orders", "orders_customer_fkey")
    with pytest.raises(NodeNotFoundError):
        is_outer_eligible(graph, "invoices", edge)


def test_tree_edge_rule_matches_the_graph_edge_rule() -> None:
    graph = make_staff_graph()
    assert is_tree_edge_outer_eligible(
        graph, TreeEdge(MANAGER_KEY, "employee", "managers")
    )
    assert not is_tree_edge_outer_eligible(
        graph, TreeEdge(MANAGER_KEY, "managers", "employee")
    )


def test_tree_edge_not_in_the_graph_raises() -> None:
    with pytest.raises(JoinTreeError, match="does not join"):
        is_tree_edge_outer_eligible(
            make_shop_graph(), TreeEdge("orders_customer_fkey", "orders", "products")
        )
