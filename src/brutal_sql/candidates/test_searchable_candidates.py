"""Unit tests for the searchable build: build_candidates(searchable=True)."""

import pytest

from brutal_sql.candidates import (
    Caps,
    build_candidates,
    candidate_trees,
    check_candidates,
    plan_searchable_candidates,
)
from brutal_sql.candidates.searchable_plan import searchable_extra_count
from brutal_sql.flow.schema_aggregation_shapes import CandidateLimitError
from brutal_sql.graph import GraphError, derived_nodes_in
from brutal_sql.graph.test_mirror_join_trees import make_staff_graph
from brutal_sql.sentences.test_derived import GRAPH, base_shop
from brutal_sql.sql.aggregation_builder import SLOT_PATTERN

CAPS = Caps(3, 1, 1, 1, 100_000)
MORE_THAN = "customer with number of orders greater than ___."


def searchable(graph=GRAPH, caps: Caps = CAPS) -> list:
    """build_candidates with searchable=True."""
    return build_candidates(graph, *caps, searchable=True)


def has_slotted_summary(tree) -> bool:
    nodes = derived_nodes_in(GRAPH, tree.tables)
    return any(node.derived_from.agg_slots for node in nodes)


def test_the_default_candidates_are_all_kept() -> None:
    default = {c.candidate_id for c in build_candidates(GRAPH, *CAPS)}
    assert default <= {c.candidate_id for c in searchable()}


def test_without_derived_nodes_or_mirrors_nothing_is_added() -> None:
    assert searchable(base_shop()) == build_candidates(base_shop(), *CAPS)


def test_a_mirror_counts_its_two_recursive_candidates() -> None:
    assert searchable_extra_count(make_staff_graph(), []) == 2
    assert searchable_extra_count(GRAPH, []) == 0


def test_slotted_summary_trees_are_kept_with_distinct_slots() -> None:
    plan = plan_searchable_candidates(GRAPH, CAPS)
    assert any(has_slotted_summary(p.tree) for p in plan.trees)
    assert not any(has_slotted_summary(t) for t in candidate_trees(GRAPH, 3))
    for candidate in searchable():
        markers = SLOT_PATTERN.findall(candidate.sql_template)
        assert (
            len(markers)
            == len(set(markers))
            == len([s for s in candidate.slots if s.startswith("agg")])
        )


def test_more_than_n_orders_is_found() -> None:
    found = [c for c in searchable() if c.sentence == MORE_THAN]
    assert len(found) == 1 and found[0].slots == ("value1",)


def test_the_plan_counts_exactly_what_is_built() -> None:
    plan = plan_searchable_candidates(GRAPH, CAPS)
    planned = sum(p.plain_count + len(p.shapes) for p in plan.trees)
    assert planned + plan.extra_count == len(searchable())


def test_no_sentence_collisions() -> None:
    check = check_candidates(searchable())
    assert check.collision_count == 0 and check.duplicates_dropped == 0


def test_over_max_candidates_stops_before_building() -> None:
    extra = plan_searchable_candidates(GRAPH, CAPS).extra_count
    with pytest.raises(CandidateLimitError, match="over max_candidates"):
        searchable(caps=CAPS._replace(max_candidates=extra - 1))


@pytest.mark.parametrize(
    "caps", [Caps(0, 1, 1, 1, 100), Caps(2, -1, 1, 1, 100), Caps(2, 1, 1, 1, 0)]
)
def test_bad_caps_raise(caps: Caps) -> None:
    with pytest.raises(GraphError):
        plan_searchable_candidates(GRAPH, caps)
