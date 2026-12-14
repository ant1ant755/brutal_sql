"""Unit tests for recursive candidates as Candidate records (ANT-117)."""

import pytest

from brutal_sql.candidates import (
    CandidateError,
    fill_candidate,
    recursive_candidate,
    recursive_search_candidates,
    searchable_recursive_candidate,
)
from brutal_sql.graph import EntityAttribute, EntityNode, Graph, RecursiveDirection
from brutal_sql.graph.test_mirror_join_trees import make_staff_graph
from brutal_sql.sql import SqlBuildError

GRAPH = make_staff_graph()
SECRET = "john' OR 1=1 -- secret-value"


def test_two_candidates_per_mirror_with_one_key_slot() -> None:
    below, above = recursive_search_candidates(GRAPH)
    assert below.candidate_id.endswith("/below") and above.candidate_id.endswith(
        "/above"
    )
    for candidate in (below, above):
        assert candidate.slots == ("value1",)
        assert candidate.value_slots[0].operators == ("=",)
        assert candidate.tree_key.startswith("recursive/")
        assert candidate.shape_id == "" and "{op1} {value1}" in candidate.sql_template


def test_record_keeps_the_recursive_template() -> None:
    below = recursive_candidate(GRAPH, "managers", RecursiveDirection.BELOW)
    record = searchable_recursive_candidate(below)
    assert record.sql_template == below.template.sql
    assert record.sentence == below.sentence
    assert record.output_columns == below.output_columns


def test_default_depth_is_20() -> None:
    below, _ = recursive_search_candidates(GRAPH)
    assert '"depth" < 20' in below.sql_template


@pytest.mark.parametrize("max_depth", [1, 100])
def test_depth_from_1_to_100_is_accepted(max_depth: int) -> None:
    below, _ = recursive_search_candidates(GRAPH, max_depth)
    assert f'"depth" < {max_depth}' in below.sql_template


@pytest.mark.parametrize("max_depth", [0, -1, 101, 1000, True, 20.0, "20", None])
def test_depth_outside_1_to_100_raises(max_depth: object) -> None:
    with pytest.raises(CandidateError, match="max_depth"):
        recursive_search_candidates(GRAPH, max_depth)  # type: ignore[arg-type]


def test_the_key_is_a_bound_parameter() -> None:
    below, _ = recursive_search_candidates(GRAPH)
    filled = fill_candidate(below, values={"value1": 1})
    assert "= %(value1)s" in filled.sql and filled.parameters == {"value1": 1}


def test_a_bad_key_never_shows_in_the_error() -> None:
    below, _ = recursive_search_candidates(GRAPH)
    with pytest.raises(SqlBuildError) as raised:
        fill_candidate(below, values={"value1": SECRET})
    assert SECRET not in str(raised.value), "the value leaked into the error"


def test_graph_without_mirrors_has_none() -> None:
    graph = Graph("shop", [EntityNode("customer", [EntityAttribute("id", "id")])])
    assert recursive_search_candidates(graph) == []


@pytest.mark.parametrize("bad", ["managers", None, 3])
def test_not_a_recursive_candidate_raises(bad: object) -> None:
    with pytest.raises(CandidateError, match="not a RecursiveCandidate"):
        searchable_recursive_candidate(bad)  # type: ignore[arg-type]


def test_not_a_graph_raises() -> None:
    with pytest.raises(CandidateError, match="not a Graph"):
        recursive_search_candidates("staff")  # type: ignore[arg-type]
