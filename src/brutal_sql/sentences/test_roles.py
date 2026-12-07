"""Tests for the readable name of a tree edge's child table (sentences.roles)."""

import pytest

from brutal_sql.graph import Edge, Graph, TreeEdge
from brutal_sql.sentences.roles import child_name, readable_name
from brutal_sql.sentences.skeleton import SkeletonSentenceError
from brutal_sql.sentences.test_skeleton_roles import (
    BILLING,
    MANAGER_KEY,
    SHIPPING,
    STAFF,
    annotated_orders,
    same_verb,
)


def graph_edge(graph: Graph, tree_edge: TreeEdge) -> Edge:
    return next(
        edge
        for edge in graph.get_node(tree_edge.parent_table).edges
        if (edge.edge_id, edge.target_table)
        == (tree_edge.edge_id, tree_edge.child_table)
    )


def test_readable_name_reads_underscores_as_spaces() -> None:
    assert readable_name("order_items") == "order items"


def test_readable_name_keeps_a_plain_name() -> None:
    assert readable_name("managers") == "managers"


def test_child_name_of_a_mirror_is_its_own_name() -> None:
    tree_edge = TreeEdge(MANAGER_KEY, "employee", "managers")
    assert child_name(STAFF, tree_edge, graph_edge(STAFF, tree_edge)) == "managers"


def test_child_name_without_a_shared_verb_has_no_role() -> None:
    graph = annotated_orders({})
    tree_edge = TreeEdge(BILLING, "orders", "address")
    assert child_name(graph, tree_edge, graph_edge(graph, tree_edge)) == "address"


def test_child_name_with_a_shared_verb_has_the_role() -> None:
    graph = same_verb("billing", "shipping")
    tree_edge = TreeEdge(BILLING, "orders", "address")
    assert child_name(graph, tree_edge, graph_edge(graph, tree_edge)) == (
        "billing address"
    )


def test_child_name_with_a_shared_verb_and_no_roles_raises() -> None:
    graph = same_verb(None, None)
    tree_edge = TreeEdge(BILLING, "orders", "address")
    with pytest.raises(SkeletonSentenceError, match="need distinct role names"):
        child_name(graph, tree_edge, graph_edge(graph, tree_edge))


@pytest.mark.parametrize("name", ["", "   ", None, 7])
def test_readable_name_of_a_blank_or_non_text_name_raises(name: object) -> None:
    with pytest.raises(SkeletonSentenceError, match="non-blank string"):
        readable_name(name)  # type: ignore[arg-type]


def test_role_name_is_read_with_spaces() -> None:
    graph = same_verb("billing_contact", "shipping_contact")
    tree_edge = TreeEdge(BILLING, "orders", "address")
    assert child_name(graph, tree_edge, graph_edge(graph, tree_edge)) == (
        "billing contact address"
    )


def test_error_names_the_edge_without_a_role_name() -> None:
    graph = same_verb("billing", None)
    tree_edge = TreeEdge(BILLING, "orders", "address")
    with pytest.raises(SkeletonSentenceError) as raised:
        child_name(graph, tree_edge, graph_edge(graph, tree_edge))
    assert f"edge '{SHIPPING}' has no role name" in str(raised.value)
    assert f"edge '{BILLING}' has no role name" not in str(raised.value)


def test_error_names_the_repeated_role_name() -> None:
    graph = same_verb("home", "home")
    tree_edge = TreeEdge(BILLING, "orders", "address")
    with pytest.raises(SkeletonSentenceError, match="'home' is used more than once"):
        child_name(graph, tree_edge, graph_edge(graph, tree_edge))
