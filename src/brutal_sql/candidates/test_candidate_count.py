"""Tests for the exact candidate count and the max_candidates cap (ANT-70 review)."""

import pytest

from brutal_sql.candidates import (
    Caps,
    build_candidates,
    plain_candidate_count,
    plain_candidates,
    plan_candidates,
)
from brutal_sql.candidates.test_builder import GRAPH, joined_tree
from brutal_sql.flow import CandidateLimitError, estimate_candidates
from brutal_sql.graph import GraphError, JoinType
from brutal_sql.sentences import SkeletonSentenceError

JOINS = [JoinType.INNER, JoinType.ANTI, JoinType.SEMI]
TREES = [joined_tree(join) for join in JOINS]


@pytest.mark.parametrize("tree", TREES, ids=[join.value for join in JOINS])
@pytest.mark.parametrize("max_attrs", [0, 1, 2, 5])
def test_plain_count_matches_plain_candidates(tree, max_attrs: int) -> None:
    expected = len(plain_candidates(GRAPH, tree, max_attrs))
    assert plain_candidate_count(GRAPH, tree, max_attrs) == expected


@pytest.mark.parametrize("max_attrs", [-1, True, 1.5, "2"])
def test_plain_count_rejects_a_bad_max_attrs(max_attrs: object) -> None:
    with pytest.raises(GraphError, match="max_attrs"):
        plain_candidate_count(GRAPH, joined_tree(), max_attrs)  # type: ignore[arg-type]


def test_plain_count_rejects_a_tree_that_is_not_a_join_tree() -> None:
    with pytest.raises(SkeletonSentenceError, match="not a JoinTree"):
        plain_candidate_count(GRAPH, "tree", 1)  # type: ignore[arg-type]


@pytest.mark.parametrize("caps", [(2, 2, 0, 0), (2, 1, 1, 1), (1, 0, 2, 2)])
def test_plan_counts_exactly_what_the_build_makes(caps: tuple) -> None:
    built = build_candidates(GRAPH, *caps)
    planned = plan_candidates(GRAPH, Caps(*caps, max_candidates=len(built)))
    assert sum(p.plain_count + len(p.shapes) for p in planned) == len(built)


@pytest.mark.parametrize("caps", [(2, 2, 0, 0), (2, 1, 1, 1), (1, 0, 2, 2)])
def test_a_run_that_fits_exactly_is_not_refused(caps: tuple) -> None:
    count = len(build_candidates(GRAPH, *caps))
    assert len(build_candidates(GRAPH, *caps, max_candidates=count)) == count


@pytest.mark.parametrize("caps", [(2, 2, 0, 0), (2, 1, 1, 1), (1, 0, 2, 2)])
def test_one_below_the_count_raises(caps: tuple) -> None:
    count = len(build_candidates(GRAPH, *caps))
    with pytest.raises(CandidateLimitError, match="max_attrs"):
        build_candidates(GRAPH, *caps, max_candidates=count - 1)


def test_variants_over_the_cap_raise_where_the_m2_09_estimate_fits() -> None:
    estimate = sum(row.total for row in estimate_candidates(GRAPH, 2, 0, 0))
    count = len(build_candidates(GRAPH, 2, 2, 0, 0))
    assert estimate < count
    with pytest.raises(CandidateLimitError):
        build_candidates(GRAPH, 2, 2, 0, 0, max_candidates=estimate)


def test_fewer_shapes_than_the_m2_09_bound_still_fit() -> None:
    estimate = sum(row.total for row in estimate_candidates(GRAPH, 1, 2, 2))
    count = len(build_candidates(GRAPH, 1, 0, 2, 2))
    assert count < estimate
    assert len(build_candidates(GRAPH, 1, 0, 2, 2, max_candidates=count)) == count


def test_plain_counts_over_the_cap_raise_before_any_shape_is_made() -> None:
    with pytest.raises(CandidateLimitError, match="at least"):
        plan_candidates(GRAPH, Caps(2, 2, 2, 2, max_candidates=1))


@pytest.mark.parametrize("max_candidates", [0, -5, True, 2.0])
def test_bad_max_candidates_raises(max_candidates: object) -> None:
    caps = Caps(2, 1, 1, 1, max_candidates)  # type: ignore[arg-type]
    with pytest.raises(GraphError, match="max_candidates"):
        plan_candidates(GRAPH, caps)
