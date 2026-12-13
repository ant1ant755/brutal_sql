"""Tests for the recursive candidates of self-referencing FKs (ANT-89), no database."""

from datetime import date

import pytest

from brutal_sql.candidates import (
    CandidateError,
    RecursiveCandidate,
    fill_recursive_candidate,
    recursive_candidate,
    recursive_candidates,
)
from brutal_sql.graph import (
    EntityAttribute,
    EntityNode,
    Graph,
    MirrorSource,
    RecursiveDirection,
    TableColumn,
    ValueType,
)
from brutal_sql.graph.test_mirror_join_trees import make_staff_graph
from brutal_sql.sentences.test_recursive import unannotated_staff_graph
from brutal_sql.sql import SqlBuildError

BELOW = RecursiveDirection.BELOW
ABOVE = RecursiveDirection.ABOVE


def mirror(name: str, column: str) -> EntityNode:
    """A mirror of employee for the self-FK employee.<column> -> employee.id."""
    source = MirrorSource("employee", column, "id", (("id", "id"), ("name", "name")))
    attributes = [EntityAttribute("id", "id"), EntityAttribute("name", "name")]
    return EntityNode(name, attributes, mirror_of=source)


def two_self_keys_graph() -> Graph:
    """employee with manager_id -> managers and mentor_id -> mentors."""
    columns = ("id", "manager_id", "mentor_id", "name")
    employee = EntityNode("employee", [EntityAttribute(c, c) for c in columns])
    graph = Graph("staff", [employee, mirror("managers", "manager_id")])
    graph.add_node(mirror("mentors", "mentor_id"))
    for column, target, verb in (
        ("manager_id", "managers", "reports to"),
        ("mentor_id", "mentors", "is mentored by"),
    ):
        graph.add_foreign_key(
            "employee", column, target, "id", verb, "has", edge_id=f"{column}_fkey"
        )
    return graph


def test_exactly_two_candidates_per_self_reference() -> None:
    candidates = recursive_candidates(make_staff_graph())
    assert [c.direction for c in candidates] == [BELOW, ABOVE]
    assert {c.mirror_table for c in candidates} == {"managers"}


def test_two_self_references_give_four_candidates() -> None:
    candidates = recursive_candidates(two_self_keys_graph())
    assert len(candidates) == 4
    assert [c.candidate_id for c in candidates] == [
        "recursive/manager_id_fkey/below",
        "recursive/manager_id_fkey/above",
        "recursive/mentor_id_fkey/below",
        "recursive/mentor_id_fkey/above",
    ]
    assert len({c.sentence for c in candidates}) == 4


def test_graph_without_self_references_has_none() -> None:
    graph = Graph("shop", [EntityNode("customer", [EntityAttribute("id", "id")])])
    assert recursive_candidates(graph) == []


def test_candidate_fields() -> None:
    below, above = recursive_candidates(make_staff_graph())
    assert isinstance(below, RecursiveCandidate)
    assert below.candidate_id == "recursive/employee_manager_id_fkey/below"
    assert below.sentence == "employee reports to managers, at any level, under ___."
    assert above.sentence == "managers above employee ___, at any level."
    assert below.output_columns == ("employee.id", "employee.name")
    assert below.edge_id == above.edge_id == "employee_manager_id_fkey"


def test_value_slot_is_the_key_compared_by_equality_only() -> None:
    below, above = recursive_candidates(make_staff_graph(), ValueType.TEXT)
    (below_slot,) = below.template.value_slots
    (above_slot,) = above.template.value_slots
    assert below_slot.column == TableColumn("employee", "manager_id")
    assert above_slot.column == TableColumn("employee", "id")
    assert below_slot.slot_id == "value1"
    assert below_slot.operators == ("=",)
    assert below_slot.value_type is ValueType.TEXT


def test_fill_binds_the_value_as_a_parameter() -> None:
    for candidate in recursive_candidates(make_staff_graph()):
        query = fill_recursive_candidate(candidate, 4242)
        assert query.parameters == {"value1": 4242}
        assert "= %(value1)s" in query.sql
        assert "4242" not in query.sql
        assert "{" not in query.sql


def test_max_depth_reaches_the_sql() -> None:
    below, _ = recursive_candidates(make_staff_graph(), max_depth=7)
    assert '"depth" < 7' in below.template.sql


@pytest.mark.parametrize("value", ["1; DROP TABLE employee", 1.5e400, True, None])
def test_fill_rejects_a_value_of_the_wrong_type_without_echoing_it(
    value: object,
) -> None:
    below, _ = recursive_candidates(make_staff_graph())
    with pytest.raises(SqlBuildError) as caught:
        fill_recursive_candidate(below, value)
    message = str(caught.value).replace(type(value).__name__, "")
    assert repr(value) not in message, "the error repeats the given value"
    assert "DROP" not in message, "the error repeats the given value"


def test_text_key_takes_text_not_numbers() -> None:
    below, _ = recursive_candidates(make_staff_graph(), ValueType.TEXT)
    assert fill_recursive_candidate(below, "E-7").parameters == {"value1": "E-7"}
    with pytest.raises(SqlBuildError, match="text"):
        fill_recursive_candidate(below, 7)
    with pytest.raises(SqlBuildError):
        fill_recursive_candidate(below, date(2026, 1, 1))


def test_fill_rejects_a_non_candidate() -> None:
    with pytest.raises(CandidateError, match="RecursiveCandidate"):
        fill_recursive_candidate("SELECT 1", 1)


def test_non_graph_is_rejected() -> None:
    with pytest.raises(CandidateError, match="not a Graph"):
        recursive_candidates("staff")


@pytest.mark.parametrize("value_type", ["number", None])
def test_bad_value_type_is_rejected(value_type: object) -> None:
    with pytest.raises(CandidateError, match="ValueType"):
        recursive_candidates(make_staff_graph(), value_type)


@pytest.mark.parametrize("max_depth", [0, True, "20"])
def test_bad_max_depth_is_rejected(max_depth: object) -> None:
    with pytest.raises(CandidateError, match="max_depth"):
        recursive_candidates(make_staff_graph(), max_depth=max_depth)


def test_unannotated_verb_is_rejected() -> None:
    with pytest.raises(CandidateError, match="annotate it first"):
        recursive_candidates(unannotated_staff_graph())


def test_one_candidate_for_an_unknown_mirror_is_rejected() -> None:
    with pytest.raises(CandidateError, match="no mirror node"):
        recursive_candidate(make_staff_graph(), "bosses", BELOW)


def test_one_candidate_with_a_bad_direction_is_rejected() -> None:
    with pytest.raises(CandidateError, match="RecursiveDirection"):
        recursive_candidate(make_staff_graph(), "managers", "below")


def test_one_candidate_for_one_mirror_and_direction() -> None:
    candidate = recursive_candidate(make_staff_graph(), "managers", ABOVE)
    assert candidate.candidate_id == "recursive/employee_manager_id_fkey/above"
    assert candidate == recursive_candidates(make_staff_graph())[1]
