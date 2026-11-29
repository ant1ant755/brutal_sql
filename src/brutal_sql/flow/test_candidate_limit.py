"""Tests for check_candidate_limit (no database)."""

import pytest

from brutal_sql.flow import (
    CandidateLimitError,
    check_candidate_limit,
    find_all_join_variants,
)
from brutal_sql.flow.test_aggregation_shapes import keyed_graph
from brutal_sql.flow.test_size_estimate import wide_graph
from brutal_sql.graph import GraphError


def test_under_the_limit_returns_the_trees() -> None:
    graph = keyed_graph()
    trees = check_candidate_limit(graph, 2, 1, 1)
    assert trees == find_all_join_variants(graph, 2)


def test_exactly_at_the_limit_returns_the_trees() -> None:
    assert len(check_candidate_limit(wide_graph(), 1, 1, 1, 157)) == 1


def test_over_the_limit_raises() -> None:
    with pytest.raises(CandidateLimitError, match="estimated 157 candidates"):
        check_candidate_limit(wide_graph(), 1, 1, 1, 156)


@pytest.mark.parametrize(
    ("caps", "message"),
    [
        ((-1, 1, 10), "max_groupby"),
        ((1, 1.5, 10), "max_aggs"),
        ((1, 1, 0), "max_candidates"),
    ],
)
def test_bad_caps_are_rejected(caps: tuple, message: str) -> None:
    with pytest.raises(GraphError, match=message):
        check_candidate_limit(wide_graph(), 1, *caps)
