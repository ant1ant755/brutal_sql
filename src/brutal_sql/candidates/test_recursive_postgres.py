"""Definition of done for ANT-89: recursive templates for a self-referencing FK.

Uses its own schema, recursive_staff, created and dropped in the local Docker
test container: john <- mark <- tom (mark reports to john, tom to mark), and
ann <-> bob, a cycle of bad data. Never skipped: start the database with
`docker compose up -d`.
"""

import dataclasses
from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, create_engine, event

from brutal_sql.candidates import (
    build_candidates,
    fill_recursive_candidate,
    recursive_candidates,
)
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import fetch_schema_graph
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import (
    Graph,
    RecursiveDirection,
    apply_annotations,
    draft_annotations,
)
from brutal_sql.sql import FilledQuery
from brutal_sql.sql.test_join_builder_postgres import open_connection

pytestmark = pytest.mark.postgres

STAFF = "recursive_staff"
STAFF_DDL = [
    f"DROP SCHEMA IF EXISTS {STAFF} CASCADE",
    f"CREATE SCHEMA {STAFF}",
    f"""CREATE TABLE {STAFF}.employee (
        id integer PRIMARY KEY, name text,
        manager_id integer REFERENCES {STAFF}.employee (id))""",
    f"""INSERT INTO {STAFF}.employee VALUES (1, 'john', NULL), (2, 'mark', 1),
        (3, 'tom', 2), (10, 'ann', NULL), (11, 'bob', 10)""",
    f"UPDATE {STAFF}.employee SET manager_id = 11 WHERE id = 10",
]
JOHN, MARK, TOM, ANN, BOB = (
    (1, "john"),
    (2, "mark"),
    (3, "tom"),
    (10, "ann"),
    (11, "bob"),
)
TICKET_QUERY = f"""WITH RECURSIVE under_root AS (
  SELECT employee.id, employee.name FROM {STAFF}.employee AS employee
  WHERE employee.manager_id = 1
  UNION ALL
  SELECT employee.id, employee.name FROM {STAFF}.employee AS employee
  JOIN under_root ON employee.manager_id = under_root.id
) SELECT * FROM under_root"""


@pytest.fixture(scope="module")
def staff_settings(
    postgres_settings: ConnectionSettings,
) -> Iterator[ConnectionSettings]:
    """Create recursive_staff in the local test container, then drop it."""
    settings = dataclasses.replace(postgres_settings, schema_name=STAFF)
    engine = create_engine(settings.to_sqlalchemy_url())
    try:
        with engine.begin() as connection:
            for statement in STAFF_DDL:
                connection.exec_driver_sql(statement)
        yield settings
        with engine.begin() as connection:
            connection.exec_driver_sql(STAFF_DDL[0])
    finally:
        engine.dispose()


@pytest.fixture
def staff(staff_settings: ConnectionSettings) -> Iterator[Connection]:
    """A connection whose statements time out after 5 s, so a loop fails fast."""
    with open_connection(staff_settings) as connection:
        connection.exec_driver_sql("SET statement_timeout = '5s'")
        yield connection


def staff_graph(settings: ConnectionSettings) -> Graph:
    """recursive_staff's graph, annotated: employee reports to managers."""
    graph = fetch_schema_graph(settings)
    annotations = draft_annotations(graph)
    for entry in annotations["tables"].values():
        entry["type"] = "entity"
    for entry in annotations["edges"].values():
        entry.update(verb_forward="reports to", verb_backward="manages")
        entry["role_name"] = None
    return apply_annotations(graph, annotations)


def run(connection: Connection, query: FilledQuery) -> list[tuple]:
    """Run a filled query with its bound parameters; rows sorted."""
    rows = connection.exec_driver_sql(query.sql, query.parameters).fetchall()
    return sorted(tuple(row) for row in rows)


def people(
    connection: Connection,
    graph: Graph,
    direction: RecursiveDirection,
    start: int,
    max_depth: int = 20,
) -> list[tuple]:
    """Return the rows below or above the employee whose key is start."""
    candidates = recursive_candidates(graph, max_depth=max_depth)
    candidate = next(c for c in candidates if c.direction is direction)
    return run(connection, fill_recursive_candidate(candidate, start))


def walk_size(
    connection: Connection, graph: Graph, start: int, max_depth: int
) -> tuple:
    """Return (rows, deepest level) the BELOW walk from start produces."""
    below, _ = recursive_candidates(graph, max_depth=max_depth)
    query = fill_recursive_candidate(below, start)
    walk, found, _ = query.sql.partition("\n)\nSELECT")
    assert found, "the recursive SQL no longer ends its CTE with ')' then SELECT"
    counted = f'{walk}\n)\nSELECT count(*), max("depth") FROM "under_root"'
    return tuple(connection.exec_driver_sql(counted, query.parameters).one())


def test_under_john_returns_mark_and_tom(
    staff_settings: ConnectionSettings, staff: Connection
) -> None:
    rows = people(staff, staff_graph(staff_settings), RecursiveDirection.BELOW, 1)
    assert rows == [MARK, TOM]
    ticket_rows = staff.exec_driver_sql(TICKET_QUERY).fetchall()
    assert rows == sorted(tuple(row) for row in ticket_rows)


def test_above_tom_returns_mark_and_john(
    staff_settings: ConnectionSettings, staff: Connection
) -> None:
    rows = people(staff, staff_graph(staff_settings), RecursiveDirection.ABOVE, 3)
    assert rows == [JOHN, MARK]


def test_nobody_is_under_tom_or_above_john(
    staff_settings: ConnectionSettings, staff: Connection
) -> None:
    graph = staff_graph(staff_settings)
    assert people(staff, graph, RecursiveDirection.BELOW, 3) == []
    assert people(staff, graph, RecursiveDirection.ABOVE, 1) == []
    assert people(staff, graph, RecursiveDirection.BELOW, 999) == []


def test_max_depth_one_gives_one_level_only(
    staff_settings: ConnectionSettings, staff: Connection
) -> None:
    graph = staff_graph(staff_settings)
    assert people(staff, graph, RecursiveDirection.BELOW, 1, max_depth=1) == [MARK]
    assert people(staff, graph, RecursiveDirection.ABOVE, 3, max_depth=1) == [MARK]


def test_a_cycle_stops_at_max_depth(
    staff_settings: ConnectionSettings, staff: Connection
) -> None:
    graph = staff_graph(staff_settings)
    assert people(staff, graph, RecursiveDirection.BELOW, 10, max_depth=5) == [
        ANN,
        BOB,
    ]
    assert people(staff, graph, RecursiveDirection.ABOVE, 11) == [ANN, BOB]
    assert walk_size(staff, graph, 10, 5) == (5, 5)
    assert walk_size(staff, graph, 10, 20) == (20, 20)


def test_the_value_is_sent_as_a_bound_parameter(
    staff_settings: ConnectionSettings, staff: Connection
) -> None:
    recorded: list[tuple[str, object]] = []

    def record(
        conn: Connection,
        cursor: object,
        statement: str,
        parameters: object,
        context: object,
        executemany: bool,
    ) -> None:
        recorded.append((statement, parameters))

    event.listen(staff, "before_cursor_execute", record)
    people(staff, staff_graph(staff_settings), RecursiveDirection.BELOW, 2)
    event.remove(staff, "before_cursor_execute", record)
    statement, parameters = recorded[-1]
    assert "= %(value1)s" in statement
    assert parameters == {"value1": 2}


def test_joins_shop_gets_two_recursive_candidates_that_run(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = annotated_shop(joins_shop_schema)
    candidates = recursive_candidates(graph)
    assert [c.candidate_id for c in candidates] == [
        "recursive/employee_manager_id_fkey/below",
        "recursive/employee_manager_id_fkey/above",
    ]
    with open_connection(joins_shop_schema) as connection:
        below = run(connection, fill_recursive_candidate(candidates[0], 1))
        above = run(connection, fill_recursive_candidate(candidates[1], 3))
    assert below == [(2, "Grace"), (3, "Linus")]
    assert above == [(1, "Ada"), (2, "Grace")]


def test_default_candidates_are_unchanged_and_do_not_collide(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = annotated_shop(joins_shop_schema)
    plain = {candidate.sentence for candidate in build_candidates(graph, 2, 1, 1, 1)}
    recursive = {candidate.sentence for candidate in recursive_candidates(graph)}
    assert not any("at any level" in sentence for sentence in plain)
    assert not plain & recursive
