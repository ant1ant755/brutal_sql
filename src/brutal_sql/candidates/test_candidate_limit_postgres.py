"""The max_candidates cap on the annotated joins_shop (ANT-70 review, should-fix).

Reproduces both cases the M2.09 estimate got wrong: caps (5, 10, 0, 0) make
34,656 candidates, which a cap of 1,000 must refuse; caps (5, 2, 2, 2) make
86,860, which a cap of 100,000 must let through. Never skipped: start the
database with `docker compose up -d`.
"""

import pytest

from brutal_sql.candidates import Caps, build_candidates, plan_candidates
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import CandidateLimitError
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph

pytestmark = pytest.mark.postgres


@pytest.fixture(scope="module")
def graph(joins_shop_schema: ConnectionSettings) -> Graph:
    return annotated_shop(joins_shop_schema)


def planned_count(graph: Graph, caps: Caps) -> int:
    return sum(p.plain_count + len(p.shapes) for p in plan_candidates(graph, caps))


def test_many_attribute_variants_are_refused_by_a_small_cap(graph: Graph) -> None:
    assert planned_count(graph, Caps(5, 10, 0, 0, 1_000_000)) == 34_656
    with pytest.raises(CandidateLimitError, match="over max_candidates 1,000"):
        build_candidates(graph, 5, 10, 0, 0, max_candidates=1_000)


def test_a_run_under_the_cap_is_not_refused(graph: Graph) -> None:
    candidates = build_candidates(graph, 5, 2, 2, 2, max_candidates=100_000)
    assert len(candidates) == 86_860


def test_a_run_one_over_the_cap_is_refused(graph: Graph) -> None:
    with pytest.raises(CandidateLimitError):
        plan_candidates(graph, Caps(5, 2, 2, 2, 86_859))


def test_the_build_never_passes_the_cap(graph: Graph) -> None:
    candidates = build_candidates(graph, 3, 2, 1, 1, max_candidates=100_000)
    count = len(candidates)
    assert count == planned_count(graph, Caps(3, 2, 1, 1, count))
    with pytest.raises(CandidateLimitError):
        build_candidates(graph, 3, 2, 1, 1, max_candidates=count - 1)
