"""Tests for the sentences of the recursive templates (ANT-89), no database."""

import pytest

from brutal_sql.graph import EntityAttribute, EntityNode, Graph, RecursiveDirection
from brutal_sql.graph.test_mirror_join_trees import make_staff_graph
from brutal_sql.sentences import (
    AT_ANY_LEVEL,
    SkeletonSentenceError,
    recursive_sentence,
)


def unannotated_staff_graph() -> Graph:
    """The staff graph with the placeholder verbs of an unannotated schema."""
    graph = make_staff_graph()
    graph.remove_foreign_key("employee", "manager_id", "managers", "id")
    graph.add_foreign_key(
        "employee",
        "manager_id",
        "managers",
        "id",
        "references",
        "referenced by",
        edge_id="employee_manager_id_fkey",
    )
    return graph


def test_below_sentence_uses_the_annotated_verb() -> None:
    sentence = recursive_sentence(
        make_staff_graph(), "managers", RecursiveDirection.BELOW
    )
    assert sentence == "employee reports to managers, at any level, under ___."


def test_above_sentence() -> None:
    sentence = recursive_sentence(
        make_staff_graph(), "managers", RecursiveDirection.ABOVE
    )
    assert sentence == "managers above employee ___, at any level."


def test_the_two_sentences_differ_and_say_any_level() -> None:
    graph = make_staff_graph()
    sentences = {
        recursive_sentence(graph, "managers", direction)
        for direction in RecursiveDirection
    }
    assert len(sentences) == 2
    assert all(AT_ANY_LEVEL in sentence for sentence in sentences)


def test_placeholder_verb_raises() -> None:
    with pytest.raises(SkeletonSentenceError, match="annotate it first"):
        recursive_sentence(
            unannotated_staff_graph(), "managers", RecursiveDirection.BELOW
        )


def test_unknown_mirror_raises() -> None:
    with pytest.raises(SkeletonSentenceError, match="no mirror node"):
        recursive_sentence(make_staff_graph(), "bosses", RecursiveDirection.BELOW)


def test_physical_table_is_not_a_mirror() -> None:
    with pytest.raises(SkeletonSentenceError, match="not a mirror node"):
        recursive_sentence(make_staff_graph(), "employee", RecursiveDirection.ABOVE)


def test_mirror_without_its_edge_raises() -> None:
    graph = make_staff_graph()
    graph.remove_foreign_key("employee", "manager_id", "managers", "id")
    with pytest.raises(SkeletonSentenceError, match="no edge"):
        recursive_sentence(graph, "managers", RecursiveDirection.BELOW)


@pytest.mark.parametrize("direction", ["below", None])
def test_bad_direction_raises(direction: object) -> None:
    with pytest.raises(SkeletonSentenceError, match="RecursiveDirection"):
        recursive_sentence(make_staff_graph(), "managers", direction)


def test_non_graph_raises() -> None:
    with pytest.raises(SkeletonSentenceError, match="not a Graph"):
        recursive_sentence("graph", "managers", RecursiveDirection.BELOW)


def test_graph_without_mirrors_has_no_mirror_node() -> None:
    graph = Graph("shop", [EntityNode("customer", [EntityAttribute("id", "id")])])
    with pytest.raises(SkeletonSentenceError):
        recursive_sentence(graph, "customer", RecursiveDirection.BELOW)


def test_above_also_needs_an_annotated_verb() -> None:
    with pytest.raises(SkeletonSentenceError, match="annotate it first"):
        recursive_sentence(
            unannotated_staff_graph(), "managers", RecursiveDirection.ABOVE
        )
