"""Definition of done for ANT-21: SQL for inner join trees runs on Postgres.

Never skipped: start the database with `docker compose up -d`.
"""

from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from sqlalchemy import Connection, create_engine

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import fetch_schema_graph, find_all_join_trees
from brutal_sql.flow.test_join_subsets_postgres import shop_without_employee
from brutal_sql.graph import JoinTree, find_spanning_trees
from brutal_sql.sql import build_join_sql

pytestmark = pytest.mark.postgres


@contextmanager
def open_connection(settings: ConnectionSettings) -> Iterator[Connection]:
    """Yield a connection to the test database, then dispose of the engine."""
    engine = create_engine(settings.to_sqlalchemy_url())
    try:
        with engine.connect() as connection:
            yield connection
    finally:
        engine.dispose()


@pytest.fixture
def shop_connection(
    joins_shop_schema: ConnectionSettings,
) -> Iterator[Connection]:
    with open_connection(joins_shop_schema) as connection:
        yield connection


def test_every_inner_tree_of_joins_shop_runs(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    trees = find_all_join_trees(graph, 5)
    assert len(trees) == 24
    for tree in trees:
        shop_connection.exec_driver_sql(build_join_sql(graph, tree)).fetchall()


def test_employee_managers_tree_returns_each_employee_with_a_manager(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    tree = find_spanning_trees(graph, ["employee", "managers"])[0]
    result = shop_connection.exec_driver_sql(build_join_sql(graph, tree))
    names = [column for column in result.keys()]
    rows = result.fetchall()
    employee_name = names.index("name")
    manager_name = len(names) - 1 - names[::-1].index("name")
    pairs = {(row[employee_name], row[manager_name]) for row in rows}
    assert pairs == {("Grace", "Ada"), ("Linus", "Grace")}


def test_managers_side_holds_only_the_seeded_managers(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    tree = JoinTree("managers", ("managers",), (), graph=graph)
    rows = shop_connection.exec_driver_sql(build_join_sql(graph, tree)).mappings()
    assert sorted((row["id"], row["name"]) for row in rows) == [
        (1, "Ada"),
        (2, "Grace"),
    ]


def test_composite_key_tree_runs(lines_schema: ConnectionSettings) -> None:
    graph = fetch_schema_graph(lines_schema)
    tree = find_spanning_trees(graph, ["order_lines", "shipments"])[0]
    sql = build_join_sql(graph, tree)
    assert " AND " in sql
    with open_connection(lines_schema) as connection:
        rows = connection.exec_driver_sql(sql).fetchall()
    assert len(rows) == 1


def test_same_tree_gives_identical_text_on_joins_shop(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    for tree in find_all_join_trees(graph, 3):
        assert build_join_sql(graph, tree) == build_join_sql(graph, tree)
