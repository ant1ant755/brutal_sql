"""Tests for output_tables and edges_outward (no database)."""

import pytest

from brutal_sql.graph import (
    Graph,
    JoinTree,
    JoinTreeError,
    JoinType,
    TreeEdge,
    edges_outward,
    find_spanning_trees,
    generate_anti_variants,
    generate_left_variants,
    output_tables,
)
from brutal_sql.graph.test_join_tree import ITEMS_ORDER, ORDERS_CUSTOMER, make_graph

ITEMS_PRODUCT = "order_items_product_id_fkey"
CHAIN = ("customers", "orders", "order_items")


@pytest.fixture
def graph() -> Graph:
    return make_graph()


def chain(graph: Graph) -> JoinTree:
    return find_spanning_trees(graph, list(CHAIN))[0]


def test_inner_tree_outputs_every_table_root_first(graph: Graph) -> None:
    tree = chain(graph)
    tables = output_tables(tree)
    assert tables[0] == tree.root
    assert sorted(tables) == sorted(CHAIN)


def test_left_variants_output_every_table(graph: Graph) -> None:
    variants = generate_left_variants(graph, chain(graph), nested_left=True)
    assert variants
    for variant in variants:
        assert sorted(output_tables(variant)) == sorted(CHAIN)


def test_one_table_tree_outputs_its_root(graph: Graph) -> None:
    tree = JoinTree("orders", ("orders",), (), graph=graph)
    assert output_tables(tree) == ["orders"]


def test_customers_with_no_orders_outputs_only_customers(graph: Graph) -> None:
    edges = (
        TreeEdge(ORDERS_CUSTOMER, "customers", "orders", JoinType.ANTI, wrapped=True),
    )
    tree = JoinTree("customers", ("customers", "orders"), edges, graph=graph)
    assert output_tables(tree) == ["customers"]


def test_anti_branch_is_left_out_whole(graph: Graph) -> None:
    edges = (
        TreeEdge(ORDERS_CUSTOMER, "customers", "orders", JoinType.ANTI, wrapped=True),
        TreeEdge(ITEMS_ORDER, "orders", "order_items"),
    )
    tree = JoinTree("customers", CHAIN, edges, graph=graph)
    assert output_tables(tree) == ["customers"]


def test_semi_branch_is_left_out(graph: Graph) -> None:
    edges = (
        TreeEdge(ORDERS_CUSTOMER, "customers", "orders"),
        TreeEdge(ITEMS_ORDER, "orders", "order_items", JoinType.SEMI, wrapped=True),
    )
    tree = JoinTree("customers", CHAIN, edges, graph=graph)
    assert output_tables(tree) == ["customers", "orders"]


def test_sibling_of_an_anti_edge_stays(graph: Graph) -> None:
    edges = (
        TreeEdge(ITEMS_ORDER, "order_items", "orders"),
        TreeEdge(ITEMS_PRODUCT, "order_items", "products", JoinType.ANTI, wrapped=True),
    )
    tables = ("order_items", "orders", "products")
    tree = JoinTree("order_items", tables, edges, graph=graph)
    assert output_tables(tree) == ["order_items", "orders"]


def test_every_anti_variant_leaves_its_anti_child_out(graph: Graph) -> None:
    for variant in generate_anti_variants(graph, chain(graph), anti_branches=True):
        anti = next(e for e in variant.edges if e.join_type is JoinType.ANTI)
        assert anti.child_table not in output_tables(variant)
        assert variant.root in output_tables(variant)


def test_edges_outward_lists_parents_before_children(graph: Graph) -> None:
    tree = chain(graph)
    seen = {tree.root}
    for edge in edges_outward(tree):
        assert edge.parent_table in seen
        seen.add(edge.child_table)
    assert len(edges_outward(tree)) == len(tree.edges)


@pytest.mark.parametrize("not_a_tree", [None, "customers", ["customers"]])
def test_output_tables_rejects_a_non_tree(not_a_tree: object) -> None:
    with pytest.raises(JoinTreeError, match="not a JoinTree"):
        output_tables(not_a_tree)  # type: ignore[arg-type]


def test_edges_outward_rejects_a_non_tree() -> None:
    with pytest.raises(JoinTreeError, match="not a JoinTree"):
        edges_outward("customers")  # type: ignore[arg-type]
