"""Tests for slotted_sentence: the skeleton with an optional value slot (ANT-88)."""

import pytest

from brutal_sql.graph import JoinType, TableColumn
from brutal_sql.sentences import (
    SkeletonSentenceError,
    SlotPhrase,
    skeleton_sentence,
    slotted_sentence,
)
from brutal_sql.sentences.test_derived import GRAPH, one_edge_tree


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
