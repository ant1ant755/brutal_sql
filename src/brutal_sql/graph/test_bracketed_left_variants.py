"""Tests for a LEFT join to a bracketed INNER branch (bracketed_left=True)."""

import pytest

from brutal_sql.graph import (
    Graph,
    JoinTree,
    JoinTreeError,
    JoinType,
    find_spanning_trees,
    generate_left_variants,
)
from brutal_sql.graph.test_join_tree import make_graph


def shape(tree: JoinTree) -> list[tuple[str, str, JoinType, bool]]:
    """Return (parent, child, join type, wrapped) of each edge, in tree order."""
    return [(e.parent_table, e.child_table, e.join_type, e.wrapped) for e in tree.edges]


def has_unbracketed_inner_under_left(tree: JoinTree) -> bool:
    """True when an INNER edge sits under a LEFT edge that is not wrapped."""
    open_left_children = {
        e.child_table
        for e in tree.edges
        if e.join_type is JoinType.LEFT and not e.wrapped
    }
    return any(
        e.parent_table in open_left_children and e.join_type is JoinType.INNER
        for e in tree.edges
    )


@pytest.fixture
def graph() -> Graph:
    return make_graph()


def chain(graph: Graph, tables: list[str]) -> JoinTree:
    return find_spanning_trees(graph, tables)[0]


def test_left_over_a_bracketed_inner_branch_is_generated(graph: Graph) -> None:
    tree = chain(graph, ["customers", "orders", "order_items"])
    variants = generate_left_variants(graph, tree, bracketed_left=True)
    assert [
        ("customers", "orders", JoinType.LEFT, True),
        ("orders", "order_items", JoinType.INNER, False),
    ] in [shape(v) for v in variants]


def test_ineligible_edge_is_fine_inside_the_bracket(graph: Graph) -> None:
    # order_items -> products is never LEFT-eligible, but may sit in a bracket.
    tables = ["customers", "orders", "order_items", "products"]
    tree = chain(graph, tables)
    variants = generate_left_variants(graph, tree, bracketed_left=True)
    wanted = [
        ("customers", "orders", JoinType.LEFT, True),
        ("orders", "order_items", JoinType.INNER, False),
        ("order_items", "products", JoinType.INNER, False),
    ]
    assert wanted in [shape(v) for v in variants]


def test_unbracketed_inner_under_left_is_never_generated(graph: Graph) -> None:
    tree = chain(graph, ["customers", "orders", "order_items", "products"])
    for nested in (False, True):
        for variant in generate_left_variants(
            graph, tree, nested_left=nested, bracketed_left=True
        ):
            assert not has_unbracketed_inner_under_left(variant)


def test_wrapped_only_on_left_edges_with_a_branch(graph: Graph) -> None:
    tree = chain(graph, ["customers", "orders", "order_items"])
    for variant in generate_left_variants(graph, tree, bracketed_left=True):
        for edge in variant.edges:
            if edge.wrapped:
                assert edge.join_type is JoinType.LEFT
                assert any(e.parent_table == edge.child_table for e in variant.edges)


def test_bracketed_variants_include_every_single_level_variant(graph: Graph) -> None:
    tree = chain(graph, ["customers", "orders", "order_items"])
    single = generate_left_variants(graph, tree)
    bracketed = generate_left_variants(graph, tree, bracketed_left=True)
    assert all(variant in bracketed for variant in single)


def test_default_never_wraps(graph: Graph) -> None:
    tree = chain(graph, ["customers", "orders", "order_items"])
    for variant in generate_left_variants(graph, tree, nested_left=True):
        assert not any(edge.wrapped for edge in variant.edges)


def test_bracketed_left_rejects_a_non_inner_tree(graph: Graph) -> None:
    tree = chain(graph, ["customers", "orders", "order_items"])
    bracketed = generate_left_variants(graph, tree, bracketed_left=True)[0]
    with pytest.raises(JoinTreeError, match="all-INNER"):
        generate_left_variants(graph, bracketed, bracketed_left=True)
