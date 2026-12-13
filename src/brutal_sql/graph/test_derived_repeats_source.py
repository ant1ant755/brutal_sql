"""Tests for repeats_its_source: a filtering summary next to its own source."""

import pytest

from brutal_sql.graph import (
    ColumnRole,
    Graph,
    JoinTree,
    JoinTreeError,
    JoinType,
    TreeEdge,
    generate_derived_nodes,
    repeats_its_source,
    unique_derived_trees,
)
from brutal_sql.sentences import skeleton_sentence
from brutal_sql.sentences.test_derived import GRAPH, VERBS, edge_to, entity

SUMMARY = "orders_by_customer"
KEY = ColumnRole.KEY
REFERRED = ("referred by", "referred")


def with_source(
    graph: Graph, source_join: JoinType, summary_join: JoinType, summary: str = SUMMARY
) -> JoinTree:
    """customer -source_join-> orders and customer -summary_join-> summary."""
    edges = (
        edge_to(graph, "customer", "orders", source_join),
        edge_to(graph, "customer", summary, summary_join),
    )
    tables = ("customer", "orders", summary)
    return JoinTree("customer", tables, edges, graph=graph)


def referrer_shop() -> Graph:
    """customer <- orders on two foreign keys: customer_id and referrer_id."""
    orders = entity("orders", ("customer_id", KEY), ("referrer_id", KEY))
    graph = Graph("shop", [entity("customer"), orders])
    for key, verbs in [("customer_id", VERBS["orders"]), ("referrer_id", REFERRED)]:
        edge_id = f"orders({key})->customer(id)"
        graph.add_foreign_key("orders", key, "customer", "id", *verbs, edge_id=edge_id)
    return generate_derived_nodes(graph, 1)


@pytest.mark.parametrize("summary_join", [JoinType.ANTI, JoinType.SEMI])
def test_summary_filtering_its_inner_joined_source_is_dropped(
    summary_join: JoinType,
) -> None:
    tree = with_source(GRAPH, JoinType.INNER, summary_join)
    assert repeats_its_source(GRAPH, tree)
    assert unique_derived_trees(GRAPH, [tree]) == []


def test_the_always_empty_example_reads_as_its_contradiction() -> None:
    tree = with_source(GRAPH, JoinType.INNER, JoinType.ANTI)
    assert skeleton_sentence(GRAPH, tree) == (
        "customer placed orders and customer not placed orders."
    )


def test_source_reached_from_the_other_side_is_dropped_too() -> None:
    edges = (
        edge_to(GRAPH, "orders", "customer", JoinType.INNER),
        edge_to(GRAPH, "customer", SUMMARY, JoinType.ANTI),
    )
    tree = JoinTree("orders", ("orders", "customer", SUMMARY), edges, graph=GRAPH)
    assert repeats_its_source(GRAPH, tree)


@pytest.mark.parametrize("summary_join", [JoinType.ANTI, JoinType.SEMI])
def test_left_joined_source_is_kept(summary_join: JoinType) -> None:
    tree = with_source(GRAPH, JoinType.LEFT, summary_join)
    assert not repeats_its_source(GRAPH, tree)
    assert unique_derived_trees(GRAPH, [tree]) == [tree]


def test_source_on_another_foreign_key_is_kept() -> None:
    graph = referrer_shop()
    by_customer = TreeEdge("orders(customer_id)->customer(id)", "customer", "orders")
    edges = (
        by_customer,
        edge_to(graph, "customer", "orders_by_referrer", JoinType.ANTI),
    )
    tables = ("customer", "orders", "orders_by_referrer")
    tree = JoinTree("customer", tables, edges, graph=graph)
    assert not repeats_its_source(graph, tree)


def test_selected_summary_next_to_its_source_is_not_a_repeat() -> None:
    tree = with_source(GRAPH, JoinType.INNER, JoinType.LEFT)
    assert not repeats_its_source(GRAPH, tree)


def test_repeats_its_source_rejects_wrong_inputs() -> None:
    tree = with_source(GRAPH, JoinType.INNER, JoinType.ANTI)
    with pytest.raises(JoinTreeError, match="not a JoinTree"):
        repeats_its_source(GRAPH, "customer")
    with pytest.raises(JoinTreeError, match="not a Graph"):
        repeats_its_source(None, tree)
