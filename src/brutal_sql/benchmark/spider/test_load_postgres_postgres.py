"""Definition of done for ANT-112 against the Docker Compose Postgres.

Never skipped: start the database with `docker compose up -d`, and fetch Spider
first (`python -m brutal_sql.benchmark.spider.fetch`).
"""

import dataclasses
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine

from brutal_sql.benchmark.spider.load_postgres import (
    SPIDER_DIRECTORY,
    LoadReport,
    load_spider,
    load_spider_database,
    quote_identifier,
    schema_name_for,
)
from brutal_sql.benchmark.spider.spider_catalog import (
    SpiderDatabase,
    SpiderForeignKey,
    dev_database_ids,
    read_spider_catalog,
)
from brutal_sql.benchmark.spider.sqlite_reader import read_sqlite_tables
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.fetch_schema_graph import fetch_schema_graph
from brutal_sql.graph import EdgeType

pytestmark = pytest.mark.postgres
GRAPH_CHECKED_DATABASES = ["pets_1", "dog_kennels", "student_transcripts_tracking"]
BROKEN_DB_ID = "test_broken_keys"


def drop_schemas(settings: ConnectionSettings, db_ids: list[str]) -> None:
    """Drop the spider_<db_id> schemas (local test container only)."""
    engine = create_engine(settings.to_sqlalchemy_url())
    try:
        with engine.begin() as connection:
            for db_id in db_ids:
                schema = quote_identifier(schema_name_for(db_id))
                connection.exec_driver_sql(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
    finally:
        engine.dispose()


@pytest.fixture(scope="session")
def dev_reports(postgres_settings: ConnectionSettings) -> Iterator[list[LoadReport]]:
    """Load every dev-split database once, then drop the schemas."""
    if not (SPIDER_DIRECTORY / "tables.json").is_file():
        pytest.fail(
            f"Spider not found in {SPIDER_DIRECTORY}; run "
            "`python -m brutal_sql.benchmark.spider.fetch` first",
            pytrace=False,
        )
    db_ids = dev_database_ids(SPIDER_DIRECTORY)
    try:
        yield load_spider(postgres_settings, SPIDER_DIRECTORY)
    finally:
        drop_schemas(postgres_settings, db_ids)


def sqlite_path(db_id: str) -> Path:
    """Path of a Spider database's SQLite file."""
    return SPIDER_DIRECTORY / "database" / db_id / f"{db_id}.sqlite"


def test_every_dev_database_loads_with_its_counts(
    dev_reports: list[LoadReport],
) -> None:
    assert [r.db_id for r in dev_reports] == dev_database_ids(SPIDER_DIRECTORY)
    assert len(dev_reports) == 20
    for report in dev_reports:
        tables = read_sqlite_tables(sqlite_path(report.db_id))
        assert report.tables == len(tables), report.db_id
        assert report.rows == sum(len(t.rows) for t in tables), report.db_id
        assert report.keys_added > 0, report.db_id


def graph_foreign_keys(settings: ConnectionSettings) -> set[SpiderForeignKey]:
    """Return the foreign keys the schema graph sees, as SpiderForeignKeys."""
    graph = fetch_schema_graph(settings)
    keys = set()
    for node in graph.nodes:
        for edge in node.edges:
            if edge.edge_type != EdgeType.FORWARD:
                continue
            pairs = [(edge.source_field, edge.target_table_field)]
            pairs.extend(edge.extra_column_pairs)
            keys.add(
                SpiderForeignKey(
                    node.name,
                    tuple(source for source, _ in pairs),
                    edge.target_table,
                    tuple(target for _, target in pairs),
                )
            )
    return keys


@pytest.mark.parametrize("db_id", GRAPH_CHECKED_DATABASES)
def test_schema_graph_has_the_foreign_keys_of_tables_json(
    dev_reports: list[LoadReport], postgres_settings: ConnectionSettings, db_id: str
) -> None:
    database = read_spider_catalog(SPIDER_DIRECTORY)[db_id]
    settings = dataclasses.replace(
        postgres_settings, schema_name=schema_name_for(db_id)
    )
    assert graph_foreign_keys(settings) == set(database.foreign_keys)


def make_broken_sqlite(path: Path) -> Path:
    """Two tables whose rows break one key each way a key can fail.

    parent also has a column named with % (as Spider's aircraft database does).
    """
    connection = sqlite3.connect(path)
    connection.executescript("""
        CREATE TABLE parent (id int, code text, "%_change" real);
        INSERT INTO parent VALUES (1, 'A', 0.5), (2, 'A', NULL);
        CREATE TABLE child (id int, parent_id int, parent_code text);
        INSERT INTO child VALUES (10, 1, 'A'), (11, 99, 'A');
        """)
    connection.commit()
    connection.close()
    return path


@pytest.fixture
def broken_report(
    postgres_settings: ConnectionSettings, tmp_path: Path
) -> Iterator[LoadReport]:
    """Load the hand-made broken database, then drop its schema."""
    database = SpiderDatabase(
        BROKEN_DB_ID,
        {"parent": ("id",), "child": ("id",)},
        (
            SpiderForeignKey("child", ("parent_id",), "parent", ("id",)),
            SpiderForeignKey("child", ("parent_code",), "parent", ("code",)),
        ),
    )
    engine = create_engine(postgres_settings.to_sqlalchemy_url())
    try:
        with engine.begin() as connection:
            yield load_spider_database(
                connection,
                database,
                make_broken_sqlite(tmp_path / "b.sqlite"),
                postgres_settings,
            )
    finally:
        engine.dispose()
        drop_schemas(postgres_settings, [BROKEN_DB_ID])


def test_failed_keys_are_reported_with_reasons_and_rows_still_load(
    broken_report: LoadReport,
) -> None:
    assert (broken_report.tables, broken_report.rows) == (2, 4)
    assert broken_report.keys_added == 2
    reasons = {f.key: f.reason for f in broken_report.failed_keys}
    assert set(reasons) == {
        "foreign key child(parent_id) -> parent(id)",
        "foreign key child(parent_code) -> parent(code)",
    }
    assert (
        "violates foreign key constraint"
        in reasons["foreign key child(parent_id) -> parent(id)"]
    )
    assert (
        "no unique constraint"
        in reasons["foreign key child(parent_code) -> parent(code)"]
    )


def reload_and_count_singers(settings: ConnectionSettings) -> tuple[LoadReport, int]:
    """Load concert_singer again; return its report and the singer row count."""
    database = read_spider_catalog(SPIDER_DIRECTORY)["concert_singer"]
    engine = create_engine(settings.to_sqlalchemy_url())
    try:
        with engine.begin() as connection:
            report = load_spider_database(
                connection, database, sqlite_path("concert_singer"), settings
            )
        with engine.connect() as connection:
            rows = connection.exec_driver_sql(
                'SELECT count(*) FROM "spider_concert_singer"."singer"'
            ).scalar_one()
    finally:
        engine.dispose()
    return report, rows


def test_reloading_gives_the_same_result(
    dev_reports: list[LoadReport], postgres_settings: ConnectionSettings
) -> None:
    first = next(r for r in dev_reports if r.db_id == "concert_singer")
    again, singer_rows = reload_and_count_singers(postgres_settings)
    tables = read_sqlite_tables(sqlite_path("concert_singer"))
    assert again == first
    assert singer_rows == len(next(t for t in tables if t.name == "singer").rows)
