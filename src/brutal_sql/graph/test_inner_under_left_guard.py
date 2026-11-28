"""Tests for the JoinTree guard against an INNER join under an unwrapped LEFT."""

import pytest

from brutal_sql.graph import (
    Graph,
    JoinTree,
    JoinTreeError,
    JoinType,
    TreeEdge,
    find_spanning_trees,
    generate_left_variants,
)
from brutal_sql.graph.test_join_tree import ITEMS_ORDER, ORDERS_CUSTOMER, make_graph

ITEMS_PRODUCT = "order_items_product_id_fkey"
TABLES = ("customers", "orders", "order_items")


def customer_tree(
    left_wrapped: bool, second: JoinType = JoinType.INNER
) -> tuple[TreeEdge, TreeEdge]:
    """customers LEFT orders, then orders -> order_items with the given type."""
    return (
        TreeEdge(ORDERS_CUSTOMER, "customers", "orders", JoinType.LEFT, left_wrapped),
        TreeEdge(ITEMS_ORDER, "orders", "order_items", second),
    )


@pytest.fixture
def graph() -> Graph:
    return make_graph()


def test_inner_under_an_unwrapped_left_is_rejected(graph: Graph) -> None:
    with pytest.raises(JoinTreeError) as caught:
        JoinTree("customers", TABLES, customer_tree(False), graph=graph)
    message = str(caught.value)
    assert ITEMS_ORDER in message and ORDERS_CUSTOMER in message
    assert "not wrapped" in message


def test_inner_under_a_wrapped_left_is_valid(graph: Graph) -> None:
    tree = JoinTree("customers", TABLES, customer_tree(True), graph=graph)
    assert tree.edges[0].wrapped


def test_left_under_an_unwrapped_left_is_valid(graph: Graph) -> None:
    edges = customer_tree(False, JoinType.LEFT)
    assert JoinTree("customers", TABLES, edges, graph=graph).edges == edges


def test_inner_deeper_under_an_unwrapped_left_is_rejected(graph: Graph) -> None:
    edges = (
        *customer_tree(False, JoinType.LEFT),
        TreeEdge(ITEMS_PRODUCT, "order_items", "products"),
    )
    with pytest.raises(JoinTreeError, match=ITEMS_PRODUCT):
        JoinTree("customers", (*TABLES, "products"), edges, graph=graph)


def test_nearest_left_decides_not_a_wrapped_left_higher_up(graph: Graph) -> None:
    # customers LEFT (wrapped) orders, orders LEFT order_items, then INNER
    # products under the unwrapped LEFT: still an inner join inside the bracket.
    edges = (
        *customer_tree(True, JoinType.LEFT),
        TreeEdge(ITEMS_PRODUCT, "order_items", "products"),
    )
    with pytest.raises(JoinTreeError, match="not wrapped"):
        JoinTree("customers", (*TABLES, "products"), edges, graph=graph)


def test_inner_above_a_left_is_valid(graph: Graph) -> None:
    edges = (
        TreeEdge(ORDERS_CUSTOMER, "customers", "orders"),
        TreeEdge(ITEMS_ORDER, "orders", "order_items", JoinType.LEFT),
    )
    assert len(JoinTree("customers", TABLES, edges, graph=graph).edges) == 2


def test_every_generated_variant_passes_the_rule(graph: Graph) -> None:
    for tables in (["customers", "orders", "order_items"], list(graph_tables(graph))):
        for tree in find_spanning_trees(graph, tables):
            for nested in (False, True):
                for bracketed in (False, True):
                    for variant in generate_left_variants(
                        graph, tree, nested_left=nested, bracketed_left=bracketed
                    ):
                        rebuilt = JoinTree(
                            variant.root, variant.tables, variant.edges, graph=graph
                        )
                        assert rebuilt == variant


def graph_tables(graph: Graph) -> tuple[str, ...]:
    """Return every table name of the graph."""
    return tuple(node.name for node in graph.nodes)
