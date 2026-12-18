"""Every pipeline version on joins_shop runs (ANT-105).

Never skipped: start the database with `docker compose up -d`. The
candidates of caps (3 tables, 2 attributes, 1 GROUP BY column, 1 aggregate)
are sorted by id and every SAMPLE_STEP-th one is kept (SAMPLE_STEP 1: all
3008, about 20 s), so the sample is fixed and holds trees of one to three
tables. For each question the sample is retrieved MATCHES_PER_CALL at a
time, as top-k matches, and every version the pipeline gives must:

* keep the fixed stage order and at most max_operators operators;
* use each word of the question for one operator only;
* fill with its bound values and run on Postgres.

Each question must give at least one version with an operator. UNION pairs
only adjacent matches here; its pairs are checked in test_pipeline_postgres
and in the ANT-104 sweep.
"""

from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, create_engine

from brutal_sql.candidates import Candidate, build_candidates, fill_candidate
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph
from brutal_sql.runtime import extract_values, read_hints
from brutal_sql.runtime.pipeline import STAGES, expand_candidates
from brutal_sql.runtime.pipeline_model import PipelineLimits, Version
from brutal_sql.scoring.retrieve import Match

pytestmark = pytest.mark.postgres

SAMPLE_STEP = 1
MATCHES_PER_CALL = 10
QUESTIONS = (
    "latest 2 orders per customer with total amount more than 5",
    "the customer with the most orders",
    "orders with total amount above average per customer",
    "running total of total amount per customer is more than 10",
    "percentage of orders with a complaint",
    "customers who placed an order or made a complaint",
    "orders more than 30 days since previous order per customer",
    "top 3 products by total quantity per category",
    "share of total amount by country",
    "products with the highest unit price",
)


@pytest.fixture(scope="module")
def graph(joins_shop_schema: ConnectionSettings) -> Graph:
    return annotated_shop(joins_shop_schema)


@pytest.fixture(scope="module")
def sample(graph: Graph) -> list[Candidate]:
    """Every SAMPLE_STEP-th candidate of the caps, by id."""
    built = sorted(build_candidates(graph, 3, 2, 1, 1), key=lambda c: c.candidate_id)
    return built[::SAMPLE_STEP]


@pytest.fixture(scope="module")
def connection(joins_shop_schema: ConnectionSettings) -> Iterator[Connection]:
    engine = create_engine(joins_shop_schema.to_sqlalchemy_url())
    try:
        with engine.connect() as open_connection:
            yield open_connection
    finally:
        engine.dispose()


def test_the_sample_holds_three_table_and_aggregation_candidates(
    sample: list[Candidate],
) -> None:
    assert any(candidate.tree_key.count("+") >= 2 for candidate in sample)
    assert any(candidate.slots for candidate in sample)


def sampled_versions(
    graph: Graph, sample: list[Candidate], question: str
) -> Iterator[Version]:
    """Yield every version of the sample, MATCHES_PER_CALL matches a call."""
    hints = read_hints(question)
    values = extract_values(question, graph, hints)
    for start in range(0, len(sample), MATCHES_PER_CALL):
        chunk = sample[start : start + MATCHES_PER_CALL]
        found = [Match(c, 0.5, rank) for rank, c in enumerate(chunk, start=1)]
        versions = expand_candidates(question, found, hints, values, graph=graph)
        assert len(versions) <= PipelineLimits().max_runtime_versions
        yield from versions


def check_version(version: Version, connection: Connection) -> None:
    """Assert the version keeps the rules and runs on Postgres."""
    assert version.operator_count <= PipelineLimits().max_operators
    positions = [STAGES.index(operator) for operator in version.operators]
    assert positions == sorted(positions), version.candidate.candidate_id
    assert len(set(version.used_words)) == len(version.used_words)
    filled = fill_candidate(version.candidate, values=dict(version.bound_values))
    with connection.begin_nested():
        connection.exec_driver_sql(filled.sql, filled.parameters).fetchall()


@pytest.mark.parametrize("question", QUESTIONS)
def test_every_sampled_version_keeps_the_rules_and_runs(
    graph: Graph, sample: list[Candidate], connection: Connection, question: str
) -> None:
    operated = 0
    for version in sampled_versions(graph, sample, question):
        check_version(version, connection)
        operated += bool(version.steps)
    assert operated, f"no operator applied for {question!r}"
