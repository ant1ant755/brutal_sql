"""Turn Spider's dev questions into benchmark records that run on Postgres.

Run against the local Docker test database only (the dev schemas are reloaded
first)::

    set -a; source .env; set +a
    poetry run python -m brutal_sql.benchmark.spider.convert

Each question's SQL is rewritten (see sql_rewrite), run on its spider_<db_id>
schema, and compared with the original SQLite result. A mismatch keeps the
record but sets needs_review; SQL that fails goes to the rejected file with the
error. Both files are written to the gitignored data/benchmark folder, since
everything derived from Spider stays out of git (CC BY-SA 4.0).
"""

import json
import logging
import os
import sqlite3
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, create_engine
from sqlalchemy.exc import SQLAlchemyError

from brutal_sql.benchmark.environment import settings_from_environment
from brutal_sql.benchmark.format import BenchmarkRecord, record_to_dict
from brutal_sql.benchmark.spider.fetch import REPOSITORY_ROOT
from brutal_sql.benchmark.spider.load_postgres import (
    SPIDER_DIRECTORY,
    load_spider,
    quote_identifier,
    schema_name_for,
)
from brutal_sql.benchmark.spider.result_rows import compare_results, json_ready_rows
from brutal_sql.benchmark.spider.sql_rewrite import (
    SqlRewriteError,
    has_top_level_limit,
    has_top_level_order_by,
    rewrite_for_postgres,
)
from brutal_sql.benchmark.spider.sqlite_reader import decode_text
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.credential_masking import mask_credentials
from brutal_sql.errors import ProcessingError, SanitizedDriverError
from brutal_sql.logging_config import configure_logging

logger = logging.getLogger(__name__)
SPIDER_LICENCE = "CC BY-SA 4.0"
STATEMENT_TIMEOUT_MILLISECONDS = 30_000
OUTPUT_DIRECTORY = REPOSITORY_ROOT / "data" / "benchmark"
RECORDS_FILE_NAME = "spider_dev.jsonl"
REJECTED_FILE_NAME = "spider_dev_rejected.jsonl"
CATEGORY_MARKERS = (
    ("must appear in the GROUP BY clause", "loose GROUP BY"),
    ("operator does not exist", "text compared with number"),
    ("function avg(text) does not exist", "text compared with number"),
    ("statement timeout", "timeout"),
)


@dataclass(frozen=True)
class RejectedQuestion:
    """A dev question whose SQL could not be run on Postgres, and why."""

    id: str
    db_id: str
    question: str
    sqlite_sql: str
    postgres_sql: str
    category: str
    reason: str


@dataclass(frozen=True)
class ConversionResult:
    """The records made from the dev split and the questions rejected."""

    records: tuple[BenchmarkRecord, ...]
    rejected: tuple[RejectedQuestion, ...]


def question_id(index: int) -> str:
    """Return the record id of the dev question at index, e.g. spider/dev/0042."""
    return f"spider/dev/{index:04d}"


def categorise(reason: str) -> str:
    """Return a short category for a rejection reason."""
    for marker, category in CATEGORY_MARKERS:
        if marker in reason:
            return category
    return "other"


def run_on_sqlite(path: Path, sql: str) -> list[tuple[Any, ...]]:
    """Run sql on a SQLite file opened read-only and return its rows."""
    if not path.is_file():
        raise FileNotFoundError(f"SQLite database {path} not found")
    connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    connection.text_factory = decode_text
    try:
        return connection.execute(sql).fetchall()
    finally:
        connection.close()


def run_on_postgres(
    connection: Connection, schema: str, sql: str
) -> list[tuple[Any, ...]]:
    """Run sql with search_path set to schema, in a savepoint, with a timeout."""
    with connection.begin_nested():
        connection.exec_driver_sql(
            f"SET LOCAL search_path TO {quote_identifier(schema)}"
        )
        connection.exec_driver_sql(
            f"SET LOCAL statement_timeout = {STATEMENT_TIMEOUT_MILLISECONDS}"
        )
        rows = connection.exec_driver_sql(sql.replace("%", "%%")).fetchall()
    return [tuple(row) for row in rows]


def _first_line(error: Exception) -> str:
    """Return the first line of an error's (driver) message."""
    return str(getattr(error, "orig", error)).strip().splitlines()[0]


def _reject(
    index: int, question: dict[str, Any], postgres_sql: str, reason: str
) -> RejectedQuestion:
    """Build the rejected entry for a dev question."""
    logger.info("%s rejected: %s", question_id(index), reason)
    return RejectedQuestion(
        question_id(index),
        question["db_id"],
        question["question"],
        question["query"],
        postgres_sql,
        categorise(reason),
        reason,
    )


def review_note(sql: str, difference: str | None, ordered: bool) -> str | None:
    """Return the needs_review text; flag differences that are likely ties."""
    if difference and ordered and has_top_level_limit(sql):
        return f"likely a tie under ORDER BY ... LIMIT: {difference}"
    return difference


def _record(
    index: int, question: dict[str, Any], sql: str, results: tuple[list, list]
) -> BenchmarkRecord:
    """Build the record for a dev question from its SQLite and Postgres rows."""
    sqlite_rows, postgres_rows = results
    ordered = has_top_level_order_by(sql)
    return BenchmarkRecord(
        id=question_id(index),
        source="spider",
        licence=SPIDER_LICENCE,
        schema=schema_name_for(question["db_id"]),
        question=question["question"],
        expected_sql=sql,
        ordered=ordered,
        patterns=(),
        expected_rows=json_ready_rows(postgres_rows),
        needs_review=review_note(
            sql, compare_results(sqlite_rows, postgres_rows, ordered), ordered
        ),
    )


def convert_question(
    connection: Connection, index: int, question: dict[str, Any], sqlite_path: Path
) -> BenchmarkRecord | RejectedQuestion:
    """Convert one dev question into a record, or a rejected entry with reason."""
    try:
        sql = rewrite_for_postgres(question["query"])
    except SqlRewriteError as error:
        return _reject(index, question, "", f"rewrite failed: {error}")
    schema = schema_name_for(question["db_id"])
    try:
        postgres_rows = run_on_postgres(connection, schema, sql)
        sqlite_rows = run_on_sqlite(sqlite_path, question["query"])
    except (SQLAlchemyError, sqlite3.Error) as error:
        # Kept, not dropped: the rejected file lists the question with the error.
        return _reject(index, question, sql, _first_line(error))
    return _record(index, question, sql, (sqlite_rows, postgres_rows))


def _convert_all(
    connection: Connection, questions: list[dict[str, Any]], spider_directory: Path
) -> ConversionResult:
    """Convert every question; split the outcomes into records and rejected."""
    records, rejected = [], []
    for index, question in enumerate(questions):
        db_id = question["db_id"]
        sqlite_path = spider_directory / "database" / db_id / f"{db_id}.sqlite"
        outcome = convert_question(connection, index, question, sqlite_path)
        (records if isinstance(outcome, BenchmarkRecord) else rejected).append(outcome)
    return ConversionResult(tuple(records), tuple(rejected))


def convert_dev_split(
    settings: ConnectionSettings, spider_directory: Path = SPIDER_DIRECTORY
) -> ConversionResult:
    """Convert every dev question; the dev schemas must already be loaded."""
    questions = json.loads((spider_directory / "dev.json").read_text("utf-8"))
    engine = create_engine(settings.to_sqlalchemy_url())
    try:
        with engine.connect() as connection, connection.begin():
            return _convert_all(connection, questions, spider_directory)
    except SQLAlchemyError as error:
        detail = mask_credentials(str(error), settings)
        cause = SanitizedDriverError(f"{type(error).__name__}: {detail}")
        raise ProcessingError(
            f"converting Spider on {settings.describe_database()} failed: {detail}"
        ) from cause
    finally:
        engine.dispose()


def write_outputs(result: ConversionResult, directory: Path) -> tuple[Path, Path]:
    """Write the records and rejected questions as JSON Lines; return both paths."""
    directory.mkdir(parents=True, exist_ok=True)
    records_path = directory / RECORDS_FILE_NAME
    rejected_path = directory / REJECTED_FILE_NAME
    records = [json.dumps(record_to_dict(r)) for r in result.records]
    rejected = [json.dumps(asdict(r)) for r in result.rejected]
    records_path.write_text("".join(f"{line}\n" for line in records), "utf-8")
    rejected_path.write_text("".join(f"{line}\n" for line in rejected), "utf-8")
    return records_path, rejected_path


def _share(count: int, total: int) -> str:
    """Return 'count (percent%)' of total."""
    return f"{count} ({100 * count / total:.1f}%)" if total else "0"


def summarise(result: ConversionResult) -> str:
    """Return totals and the share of rejected and needs_review questions."""
    total = len(result.records) + len(result.rejected)
    review = sum(1 for record in result.records if record.needs_review)
    categories: dict[str, int] = {}
    for item in result.rejected:
        categories[item.category] = categories.get(item.category, 0) + 1
    lines = [
        f"dev questions: {total}",
        f"records: {_share(len(result.records), total)}",
        f"  of which needs_review: {_share(review, total)}",
        f"rejected: {_share(len(result.rejected), total)}",
    ]
    lines.extend(f"  {name}: {n}" for name, n in sorted(categories.items()))
    return "\n".join(lines)


def main() -> None:
    """Reload the dev schemas, convert the dev split and write both files."""
    configure_logging()
    settings = settings_from_environment(os.environ)
    load_spider(settings)
    result = convert_dev_split(settings)
    paths = write_outputs(result, OUTPUT_DIRECTORY)
    print(summarise(result))
    print("wrote", *(path.relative_to(REPOSITORY_ROOT) for path in paths))


if __name__ == "__main__":
    main()
