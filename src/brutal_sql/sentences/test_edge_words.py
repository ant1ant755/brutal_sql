"""Tests for edge_words: the graph edge and verb behind a tree edge (ANT-88)."""

from dataclasses import replace

import pytest

from brutal_sql.graph import JoinType, TreeEdge
from brutal_sql.sentences import SkeletonSentenceError
from brutal_sql.sentences.edge_words import describe, graph_edge_for, real_verb
from brutal_sql.sentences.test_derived import GRAPH, edge_to

ORDERS_EDGE = edge_to(GRAPH, "customer", "orders", JoinType.INNER)


def test_graph_edge_for_finds_the_walked_edge_and_its_verb() -> None:
    edge = graph_edge_for(GRAPH, ORDERS_EDGE)
    assert edge.target_table == "orders"
    assert real_verb(ORDERS_EDGE, edge) == "placed"


@pytest.mark.parametrize(
    "tree_edge",
    [
        TreeEdge("missing_fk", "customer", "orders"),
        TreeEdge("missing_fk", "nowhere", "orders"),
    ],
)
def test_graph_edge_for_rejects_an_unknown_edge(tree_edge: TreeEdge) -> None:
    with pytest.raises(SkeletonSentenceError, match="is not in the graph"):
        graph_edge_for(GRAPH, tree_edge)


def test_real_verb_rejects_a_placeholder() -> None:
    edge = graph_edge_for(GRAPH, ORDERS_EDGE)
    placeholder = replace(edge, verb_label="TODO")
    with pytest.raises(SkeletonSentenceError, match="placeholder"):
        real_verb(ORDERS_EDGE, placeholder)


def test_describe_names_the_edge_and_its_tables() -> None:
    assert describe(ORDERS_EDGE) == (
        f"edge {ORDERS_EDGE.edge_id!r} (customer -> orders)"
    )
