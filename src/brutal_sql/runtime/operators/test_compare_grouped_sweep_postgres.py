"""ANT-124 DoD 4: a bounded sweep of grouped MAX / MIN versions on joins_shop.

Never skipped: start the database with `docker compose up -d`. Every
aggregation candidate of caps (3 tables, 2 attributes, 1 GROUP BY column, 1
aggregate) goes through the operator pipeline for each question. For each
version whose last step is compare_overall, the version it was built from
is run too, and its rows are filtered by hand to those whose compared column
equals the MAX or MIN of that column: the two must hold the same rows. The
sweep runs on the shared rows and again with tie rows added in a
transaction that is rolled back.
"""

from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, create_engine

from brutal_sql.candidates import Candidate, build_candidates
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph
from brutal_sql.runtime import read_hints
from brutal_sql.runtime.operators import CompareOverallOperator
from brutal_sql.runtime.operators.test_compare_grouped_postgres import TIES
from brutal_sql.runtime.pipeline_hints import stage_hints
from brutal_sql.runtime.pipeline_model import Version
from brutal_sql.runtime.test_pipeline_postgres import expand, run

pytestmark = pytest.mark.postgres

QUESTIONS = (
    "the customer with the most orders",
    "the customer with the fewest orders",
    "the product with the highest total quantity",
    "the product with the lowest total quantity",
    "the country with the highest average total amount",
    "the customer with the most order items",
    "the product with the fewest orders",
    "the order with the most complaints",
)
BATCH = 10


@pytest.fixture(scope="module")
def graph(joins_shop_schema: ConnectionSettings) -> Graph:
    return annotated_shop(joins_shop_schema)


@pytest.fixture(scope="module")
def grouped(graph: Graph) -> list[Candidate]:
    """Every aggregation candidate of the caps, by id."""
    built = build_candidates(graph, 3, 2, 1, 1)
    return sorted((c for c in built if c.is_aggregation), key=lambda c: c.candidate_id)


@pytest.fixture(scope="module")
def compared(
    graph: Graph, grouped: list[Candidate]
) -> list[tuple[str, Version, Version]]:
    """(question, version, the version it was built from) for each grouped
    compare_overall version of the sweep."""
    found = []
    for question in QUESTIONS:
        for start in range(0, len(grouped), BATCH):
            versions = expand(graph, question, *grouped[start : start + BATCH])
            found += [
                (question, version, base_of(versions, version))
                for version in versions
                if version.operators[-1:] == ("compare_overall",)
            ]
    return found


@pytest.fixture
def connection(joins_shop_schema: ConnectionSettings) -> Iterator[Connection]:
    """A connection whose changes are always rolled back."""
    engine = create_engine(joins_shop_schema.to_sqlalchemy_url())
    try:
        with engine.connect() as open_connection:
            transaction = open_connection.begin()
            try:
                yield open_connection
            finally:
                transaction.rollback()
    finally:
        engine.dispose()


def base_of(versions: list[Version], version: Version) -> Version:
    """Return the version with the same base and all steps but the last."""
    (base,) = [
        found
        for found in versions
        if found.base == version.base and found.steps == version.steps[:-1]
    ]
    return base


def compared_index(graph: Graph, question: str, base: Version) -> tuple[int, str]:
    """Return the index of the column compare_overall compares, and MAX / MIN."""
    (hint,) = stage_hints(question, read_hints(question))["compare_overall"]
    parameters = {"hint": hint, "question": question}
    chosen = CompareOverallOperator(graph).choose(base.candidate, parameters)
    assert chosen is not None and chosen.item.is_aggregate
    return base.candidate.output_columns.index(chosen.item.name), chosen.function


def filtered_by_hand(rows: list[tuple], index: int, function: str) -> list[tuple]:
    """Return the rows whose column at index equals its MAX or MIN (NULLs out)."""
    values = [row[index] for row in rows if row[index] is not None]
    if not values:
        return []
    extreme = max(values) if function == "MAX" else min(values)
    return sorted((row for row in rows if row[index] == extreme), key=repr)


def test_the_sweep_holds_grouped_versions_of_three_table_trees(
    compared: list[tuple[str, Version, Version]],
) -> None:
    assert len(compared) >= 50, len(compared)
    trees = {version.candidate.tree_key for _, version, _ in compared}
    assert any(tree.count("+") >= 2 for tree in trees)
    functions = {"MAX(" in v.candidate.sql_template for _, v, _ in compared}
    assert functions == {True, False}, "both MAX and MIN versions"
    assert all(v.candidate.is_aggregation for _, v, _ in compared)


@pytest.mark.parametrize("extra", [[], TIES], ids=["shared rows", "with ties"])
def test_every_grouped_version_equals_its_base_filtered_by_hand(
    graph: Graph,
    compared: list[tuple[str, Version, Version]],
    connection: Connection,
    extra: list[str],
) -> None:
    for statement in extra:
        connection.exec_driver_sql(statement)
    for question, version, base in compared:
        index, function = compared_index(graph, question, base)
        expected = filtered_by_hand(run(connection, base), index, function)
        got = sorted(run(connection, version), key=repr)
        assert got == expected, (question, version.candidate.candidate_id)
