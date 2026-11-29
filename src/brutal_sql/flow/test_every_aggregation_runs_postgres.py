"""ANT-61: every aggregation shape on joins_shop runs with every function.

All tables, the employee self-join and its managers mirror included. A shape
with AGG slots runs once per function (SUM, AVG, MIN, MAX in every slot); a
shape without slots runs once. Each query is wrapped in LIMIT 1. A failure
names the shape id and the SQL, with driver text masked. Never skipped: if
the Docker Postgres is not running the fixture fails (start it with
`docker compose up -d`).
"""

import dataclasses
from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.credential_masking import mask_credentials
from brutal_sql.flow import (
    NamedShape,
    fetch_schema_graph,
    find_all_join_variants,
    generate_aggregation_shapes,
)
from brutal_sql.graph import Graph, GraphError
from brutal_sql.sql import (
    AGG_FUNCTIONS,
    SqlBuildError,
    build_aggregation_sql,
    fill_agg_slots,
)

pytestmark = pytest.mark.postgres

MAX_TABLES, MAX_GROUPBY, MAX_AGGS = 5, 2, 2


@pytest.fixture
def connection(joins_shop_schema: ConnectionSettings) -> Iterator[Connection]:
    engine = create_engine(joins_shop_schema.to_sqlalchemy_url())
    try:
        with engine.connect() as open_connection:
            yield open_connection
    finally:
        engine.dispose()


def every_shape(graph: Graph) -> list[NamedShape]:
    """Every M2.07 shape of every join tree up to MAX_TABLES tables."""
    return [
        named
        for tree in find_all_join_variants(graph, MAX_TABLES)
        for named in generate_aggregation_shapes(graph, tree, MAX_GROUPBY, MAX_AGGS)
    ]


def filled_queries(graph: Graph, named: NamedShape) -> list[str]:
    """The shape's SQL once per function, or once when it has no AGG slot."""
    template = build_aggregation_sql(graph, named.shape)
    slots = [slot.slot_id for slot in named.shape.agg_slots]
    if not slots:
        return [template]
    return [
        fill_agg_slots(template, {slot: function for slot in slots})
        for function in sorted(AGG_FUNCTIONS)
    ]


def failure(
    named: NamedShape, sql: str, error: Exception, settings: ConnectionSettings
) -> str:
    """A failure message with the shape id, the SQL and masked driver text."""
    detail = mask_credentials(str(error), settings)
    return f"shape {named.shape_id} failed:\n{sql}\n{detail}"


def run_shape(
    connection: Connection,
    graph: Graph,
    named: NamedShape,
    settings: ConnectionSettings,
) -> tuple[int, list[str]]:
    """Run one shape with every function; return (queries run, failures)."""
    try:
        queries = filled_queries(graph, named)
    except (GraphError, SqlBuildError) as error:
        return 0, [failure(named, "(SQL could not be built)", error, settings)]
    failures = []
    for sql in queries:
        try:
            connection.execute(text(f"SELECT * FROM ({sql}) AS q LIMIT 1")).all()
        except SQLAlchemyError as error:
            connection.rollback()
            failures.append(failure(named, sql, error, settings))
    return len(queries), failures


def test_every_shape_runs_with_every_function(
    joins_shop_schema: ConnectionSettings, connection: Connection
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    shapes = every_shape(graph)
    failures: list[str] = []
    ran = 0
    for named in shapes:
        count, failed = run_shape(connection, graph, named, joins_shop_schema)
        ran, failures = ran + count, failures + failed
    summary = f"{len(failures)} of {ran} queries failed:\n" + "\n\n".join(failures[:5])
    assert len(failures) == 0, summary
    assert {"managers", "employee"} <= {t for n in shapes for t in n.shape.tree.tables}
    assert ran > 100_000


def test_a_failure_names_the_shape_and_sql_but_no_credentials(
    joins_shop_schema: ConnectionSettings,
) -> None:
    settings = dataclasses.replace(
        joins_shop_schema, username="FAKE_USER_8Q2", password="FAKE_PASS_4Z7"
    )
    named = every_shape(fetch_schema_graph(joins_shop_schema))[0]
    error = SQLAlchemyError("login failed for FAKE_USER_8Q2 with FAKE_PASS_4Z7")
    message = failure(named, "SELECT 1", error, settings)
    leaked = "FAKE_USER_8Q2" in message or "FAKE_PASS_4Z7" in message
    assert not leaked, "the failure message shows a database credential"
    names_both = named.shape_id in message and "SELECT 1" in message
    assert names_both, "the failure message must name the shape id and the SQL"
