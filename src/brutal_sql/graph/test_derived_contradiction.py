"""Tests for contradicts_its_source: a summary and its source disagree (ANT-90)."""

import pytest

from brutal_sql.candidates import candidate_trees
from brutal_sql.flow import find_all_join_variants
from brutal_sql.graph import (
    ColumnRole,
    Graph,
    JoinTree,
    JoinTreeError,
    JoinType,
    contradicts_its_source,
    generate_derived_nodes,
)
from brutal_sql.sentences.test_derived import GRAPH, edge_to, entity, one_edge_tree

SUMMARY, ORDERS = "orders_by_customer", "orders"
KEY = ColumnRole.KEY


def tree_of(graph: Graph, *edges: tuple[str, str, JoinType]) -> JoinTree:
    """A customer-rooted tree of graph from (parent, child, join type) edges."""
    tree_edges = tuple(edge_to(graph, *edge) for edge in edges)
    tables = ("customer", *(child for _, child, _ in edges))
    return JoinTree("customer", tables, tree_edges, graph=graph)


def complaint_shop(about_is_nullable: bool) -> Graph:
    """customer <- orders, customer <- complaints -> orders, with derived nodes."""
    complaints = entity("complaints", ("customer_id", KEY), ("order_id", KEY))
    orders = entity("orders", ("customer_id", KEY))
    graph = Graph("shop", [entity("customer"), orders, complaints])
    for source, key, target, edge_id in [
        ("orders", "customer_id", "customer", "placed"),
        ("complaints", "customer_id", "customer", "filed"),
    ]:
        graph.add_foreign_key(source, key, target, "id", "by", "has", edge_id=edge_id)
    about = {"edge_id": "about", "nullable": about_is_nullable}
    graph.add_foreign_key(
        "complaints", "order_id", "orders", "id", "on", "has", **about
    )
    return generate_derived_nodes(graph, 1)


def anti_complaints_with_order(graph: Graph) -> JoinTree:
    """customer INNER complaints_by_customer ANTI (complaints INNER orders)."""
    return tree_of(
        graph,
        ("customer", "complaints_by_customer", JoinType.INNER),
        ("customer", "complaints", JoinType.ANTI),
        ("complaints", "orders", JoinType.INNER),
    )


@pytest.mark.parametrize(
    "summary_join, source_join",
    [
        (JoinType.INNER, JoinType.ANTI),
        (JoinType.SEMI, JoinType.ANTI),
        (JoinType.ANTI, JoinType.SEMI),
        (JoinType.ANTI, JoinType.INNER),
    ],
)
def test_opposite_needs_are_always_empty(
    summary_join: JoinType, source_join: JoinType
) -> None:
    tree = tree_of(
        GRAPH, ("customer", SUMMARY, summary_join), ("customer", ORDERS, source_join)
    )
    assert contradicts_its_source(GRAPH, tree)


def test_an_anti_source_with_an_always_passing_join_below_is_empty() -> None:
    graph = complaint_shop(about_is_nullable=False)
    assert contradicts_its_source(graph, anti_complaints_with_order(graph))


@pytest.mark.parametrize(
    "summary_join, source_join",
    [
        (JoinType.INNER, JoinType.SEMI),
        (JoinType.LEFT, JoinType.ANTI),
        (JoinType.INNER, JoinType.LEFT),
        (JoinType.ANTI, JoinType.ANTI),
    ],
)
def test_agreeing_or_left_joins_are_not_empty(
    summary_join: JoinType, source_join: JoinType
) -> None:
    tree = tree_of(
        GRAPH, ("customer", SUMMARY, summary_join), ("customer", ORDERS, source_join)
    )
    assert not contradicts_its_source(GRAPH, tree)


def test_an_anti_source_with_a_condition_below_is_not_empty() -> None:
    tree = tree_of(
        GRAPH,
        ("customer", SUMMARY, JoinType.INNER),
        ("customer", ORDERS, JoinType.ANTI),
        ("orders", "order_items", JoinType.INNER),
    )
    assert not contradicts_its_source(GRAPH, tree)


def test_a_nullable_join_below_an_anti_source_is_a_condition() -> None:
    graph = complaint_shop(about_is_nullable=True)
    assert not contradicts_its_source(graph, anti_complaints_with_order(graph))


def test_a_contradiction_inside_an_anti_branch_is_not_empty() -> None:
    edges = (
        edge_to(GRAPH, "order_items", "orders", JoinType.INNER),
        edge_to(GRAPH, "orders", "customer", JoinType.ANTI),
        edge_to(GRAPH, "customer", SUMMARY, JoinType.INNER),
        edge_to(GRAPH, "customer", "complaints", JoinType.INNER),
    )
    tables = ("order_items", "orders", "customer", SUMMARY, "complaints")
    tree = JoinTree("order_items", tables, edges, graph=GRAPH)
    assert not contradicts_its_source(GRAPH, tree)


def test_a_tree_without_its_source_or_a_summary_is_not_empty() -> None:
    assert not contradicts_its_source(GRAPH, one_edge_tree(GRAPH, SUMMARY))
    assert not contradicts_its_source(
        GRAPH, one_edge_tree(GRAPH, ORDERS, JoinType.ANTI)
    )


def test_a_source_on_another_foreign_key_is_not_empty() -> None:
    graph = complaint_shop(about_is_nullable=False)
    tree = tree_of(
        graph,
        ("customer", "complaints_by_customer", JoinType.INNER),
        ("customer", ORDERS, JoinType.INNER),
        ("orders", "complaints", JoinType.ANTI),
    )
    assert not contradicts_its_source(graph, tree)


def test_candidate_trees_drop_the_always_empty_trees() -> None:
    every = find_all_join_variants(GRAPH, 3)
    kept = candidate_trees(GRAPH, 3)
    assert any(contradicts_its_source(GRAPH, tree) for tree in every)
    assert not any(contradicts_its_source(GRAPH, tree) for tree in kept)


def test_contradicts_its_source_rejects_wrong_inputs() -> None:
    tree = one_edge_tree(GRAPH, SUMMARY)
    with pytest.raises(JoinTreeError):
        contradicts_its_source(GRAPH, "customer")
    with pytest.raises(JoinTreeError):
        contradicts_its_source(None, tree)
