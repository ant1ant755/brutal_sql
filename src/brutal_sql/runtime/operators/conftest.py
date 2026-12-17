"""Fixtures for the compare_group Postgres tests (ANT-101): a LeetCode #181
employee table in the local Docker container, created and dropped per module,
and the annotated joins_shop graph with its candidates.

Joe (70000) reports to Sam (60000), Henry (80000) to Max (90000); Sam and
Max have no manager.
"""

import dataclasses
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import create_engine

from brutal_sql.candidates import Candidate, build_candidates
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.annotated_graph import build_annotated_graph
from brutal_sql.flow.fetch_schema_graph import fetch_schema_graph
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph, draft_annotations

EMPLOYEE_SCHEMA = "ant101_employee_181"
EMPLOYEE_DDL = [
    f"DROP SCHEMA IF EXISTS {EMPLOYEE_SCHEMA} CASCADE",
    f"CREATE SCHEMA {EMPLOYEE_SCHEMA}",
    f"""CREATE TABLE {EMPLOYEE_SCHEMA}.employee (
        id integer PRIMARY KEY, name text, salary integer,
        manager_id integer REFERENCES {EMPLOYEE_SCHEMA}.employee (id))""",
    f"""INSERT INTO {EMPLOYEE_SCHEMA}.employee VALUES (1, 'Joe', 70000, 3),
        (2, 'Henry', 80000, 4), (3, 'Sam', 60000, NULL), (4, 'Max', 90000, NULL)""",
]


@pytest.fixture(scope="module")
def employee_181(
    postgres_settings: ConnectionSettings,
) -> Iterator[ConnectionSettings]:
    """Create the LeetCode #181 employee table, then drop it (local container)."""
    settings = dataclasses.replace(postgres_settings, schema_name=EMPLOYEE_SCHEMA)
    engine = create_engine(settings.to_sqlalchemy_url())
    try:
        with engine.begin() as connection:
            for statement in EMPLOYEE_DDL:
                connection.exec_driver_sql(statement)
        yield settings
    finally:
        with engine.begin() as connection:
            connection.exec_driver_sql(EMPLOYEE_DDL[0])
        engine.dispose()


def employee_annotations(graph: Graph) -> dict[str, Any]:
    """Return the #181 annotations: entity tables, "reports to" / "manages"."""
    annotations: dict[str, Any] = draft_annotations(graph)
    for entry in annotations["tables"].values():
        entry["type"] = "entity"
    for entry in annotations["edges"].values():
        entry.update(verb_forward="reports to", verb_backward="manages")
        entry.update(role_name="manager")
    return annotations


@pytest.fixture(scope="module")
def employee_graph(employee_181: ConnectionSettings) -> Graph:
    annotations = employee_annotations(fetch_schema_graph(employee_181))
    return build_annotated_graph(employee_181, annotations)


@pytest.fixture(scope="module")
def employee_candidates(employee_graph: Graph) -> list[Candidate]:
    return build_candidates(employee_graph, 2, 3, 1, 1)


@pytest.fixture(scope="module")
def shop_graph(joins_shop_schema: ConnectionSettings) -> Graph:
    return annotated_shop(joins_shop_schema)


@pytest.fixture(scope="module")
def shop_candidates(shop_graph: Graph) -> list[Candidate]:
    return build_candidates(shop_graph, 2, 1, 1, 1)
