"""Tests for expand_candidates(..., deeper=...) (ANT-128), on a hand-built graph."""

import pytest

from brutal_sql.runtime import extract_values, read_hints
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.pipeline import expand_candidates
from brutal_sql.runtime.pipeline_model import PipelineLimits, Version
from brutal_sql.runtime.test_pipeline_depth import (
    CUSTOMERS,
    GRAPH,
    ITEMS,
    LATEST_2,
    ORDERS,
    ranked,
)
from brutal_sql.scoring.retrieve import Match


def expand_with(
    question: str,
    top: list[Match],
    deeper: object,
    limits: PipelineLimits | None = None,
) -> list[Version]:
    """Return the versions of top plus the deeper matches."""
    hints = read_hints(question)
    values = extract_values(question, GRAPH, hints)
    return expand_candidates(
        question, top, hints, values, graph=GRAPH, limits=limits, deeper=deeper
    )


def test_a_deeper_match_goes_through_the_stages_after_the_top_k() -> None:
    customers, orders = ranked(CUSTOMERS, ORDERS)
    versions = expand_with(LATEST_2, [customers], [orders])
    assert versions[0].base == customers
    ranked_orders = [v for v in versions if v.operators == ("top_n_per_group",)]
    assert len(ranked_orders) == 1 and ranked_orders[0].base == orders
    assert ranked_orders[0].base.rank == 2


def test_no_deeper_matches_gives_the_versions_of_the_top_k_alone() -> None:
    top = ranked(CUSTOMERS, ORDERS)
    assert expand_with(LATEST_2, top, []) == expand_with(LATEST_2, top, ())


def test_the_version_limit_covers_the_deeper_matches_too() -> None:
    customers, orders, items = ranked(CUSTOMERS, ORDERS, ITEMS)
    limits = PipelineLimits(max_runtime_versions=2)
    versions = expand_with(LATEST_2, [customers], [orders, items], limits)
    assert len(versions) == 2
    assert all(version.operator_count == 1 for version in versions)


@pytest.mark.parametrize("deeper", [None, "orders", [ORDERS], [1]])
def test_deeper_must_be_a_sequence_of_matches(deeper: object) -> None:
    with pytest.raises(OperatorError, match="deeper must be a sequence of Match"):
        expand_with(LATEST_2, ranked(CUSTOMERS), deeper)
