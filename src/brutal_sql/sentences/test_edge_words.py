"""Tests for edge_words and the derived-node helpers of the skeleton (ANT-88)."""

from dataclasses import replace

import pytest

from brutal_sql.graph import JoinType, TableColumn, TreeEdge
from brutal_sql.sentences import (
    SkeletonSentenceError,
    SlotPhrase,
    derived_edge_phrase,
    skeleton_sentence,
    slotted_sentence,
)
from brutal_sql.sentences.derived import is_derived_table
from brutal_sql.sentences.edge_words import describe, graph_edge_for, real_verb
from brutal_sql.sentences.test_derived_sentences import GRAPH, edge_to, one_edge_tree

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


def test_derived_edge_phrase_is_none_for_a_plain_child() -> None:
    tree = one_edge_tree(GRAPH, "orders")
    assert derived_edge_phrase(GRAPH, tree, tree.edges[0], "customer") is None


def test_derived_edge_phrase_for_a_derived_child() -> None:
    tree = one_edge_tree(GRAPH, "orders_by_customer", JoinType.LEFT)
    phrase = derived_edge_phrase(GRAPH, tree, tree.edges[0], "customer")
    assert phrase == "customer with number of orders, including none"


def test_is_derived_table() -> None:
    assert is_derived_table(GRAPH, "orders_by_customer")
    assert not is_derived_table(GRAPH, "orders")
    assert not is_derived_table(GRAPH, "nowhere")


def test_slotted_sentence_without_a_slot_is_the_skeleton() -> None:
    tree = one_edge_tree(GRAPH, "orders_by_customer", JoinType.SEMI)
    assert slotted_sentence(GRAPH, tree, None) == skeleton_sentence(GRAPH, tree)


def test_slotted_sentence_rejects_a_bad_graph_or_operator() -> None:
    tree = one_edge_tree(GRAPH, "orders_by_customer", JoinType.SEMI)
    slot = SlotPhrase(TableColumn("orders_by_customer", "count_orders"), "~")
    with pytest.raises(SkeletonSentenceError):
        slotted_sentence(None, tree, None)
    with pytest.raises(SkeletonSentenceError, match="operators"):
        slotted_sentence(GRAPH, tree, slot)
