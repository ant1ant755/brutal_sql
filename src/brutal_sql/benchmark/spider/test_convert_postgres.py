"""Definition of done for ANT-113 against the Docker Compose Postgres.

Never skipped: start the database with `docker compose up -d`, and fetch Spider
first (`python -m brutal_sql.benchmark.spider.fetch`).
"""

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine

from brutal_sql.benchmark.loader import load_benchmark
from brutal_sql.benchmark.spider.convert import (
    ConversionResult,
    convert_dev_split,
    question_id,
    run_on_postgres,
    run_on_sqlite,
    write_outputs,
)
from brutal_sql.benchmark.spider.load_postgres import (
    SPIDER_DIRECTORY,
    load_spider,
    quote_identifier,
    schema_name_for,
)
from brutal_sql.benchmark.spider.result_rows import compare_results
from brutal_sql.benchmark.spider.spider_catalog import dev_database_ids
from brutal_sql.db.connection_settings import ConnectionSettings

pytestmark = pytest.mark.postgres


def dev_questions() -> list[dict]:
    """Spider's dev questions."""
    return json.loads((SPIDER_DIRECTORY / "dev.json").read_text("utf-8"))


@pytest.fixture(scope="session")
def conversion(postgres_settings: ConnectionSettings) -> Iterator[ConversionResult]:
    """Load the dev schemas and convert the dev split once; drop the schemas."""
    if not (SPIDER_DIRECTORY / "dev.json").is_file():
        pytest.fail(
            f"Spider not found in {SPIDER_DIRECTORY}; run "
            "`python -m brutal_sql.benchmark.spider.fetch` first",
            pytrace=False,
        )
    load_spider(postgres_settings, SPIDER_DIRECTORY)
    try:
        yield convert_dev_split(postgres_settings, SPIDER_DIRECTORY)
    finally:
        engine = create_engine(postgres_settings.to_sqlalchemy_url())
        with engine.begin() as connection:
            for db_id in dev_database_ids(SPIDER_DIRECTORY):
                schema = quote_identifier(schema_name_for(db_id))
                connection.exec_driver_sql(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
        engine.dispose()


def test_every_dev_question_is_a_record_or_rejected(
    conversion: ConversionResult,
) -> None:
    ids = [r.id for r in conversion.records] + [r.id for r in conversion.rejected]
    assert sorted(ids) == [question_id(i) for i in range(len(dev_questions()))]
    assert all(item.reason and item.category for item in conversion.rejected)


def test_records_not_needing_review_match_sqlite(
    conversion: ConversionResult, postgres_settings: ConnectionSettings
) -> None:
    questions = dev_questions()
    engine = create_engine(postgres_settings.to_sqlalchemy_url())
    mismatches = []
    with engine.connect() as connection, connection.begin():
        for record in conversion.records:
            if record.needs_review:
                continue
            question = questions[int(record.id.rsplit("/", 1)[1])]
            db_id = question["db_id"]
            sqlite_path = SPIDER_DIRECTORY / "database" / db_id / f"{db_id}.sqlite"
            postgres = run_on_postgres(connection, record.schema, record.expected_sql)
            sqlite = run_on_sqlite(sqlite_path, question["query"])
            if compare_results(sqlite, postgres, record.ordered):
                mismatches.append(record.id)
    engine.dispose()
    assert mismatches == []


def test_records_carry_spider_source_licence_and_rows(
    conversion: ConversionResult,
) -> None:
    for record in conversion.records:
        assert (record.source, record.licence) == ("spider", "CC BY-SA 4.0")
        assert record.schema.startswith("spider_")
        assert record.expected_rows is not None


def test_written_records_load_back(
    conversion: ConversionResult, tmp_path: Path
) -> None:
    records_path, rejected_path = write_outputs(conversion, tmp_path)
    assert load_benchmark(records_path) == list(conversion.records)
    assert len(rejected_path.read_text().splitlines()) == len(conversion.rejected)
