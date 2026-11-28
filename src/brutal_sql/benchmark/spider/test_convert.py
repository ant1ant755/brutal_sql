"""Unit tests for the Spider converter's helpers (no database needed)."""

import json
import sqlite3
from pathlib import Path

import pytest

from brutal_sql.benchmark.format import BenchmarkRecord
from brutal_sql.benchmark.loader import load_benchmark
from brutal_sql.benchmark.spider.convert import (
    ConversionResult,
    RejectedQuestion,
    categorise,
    question_id,
    review_note,
    run_on_sqlite,
    summarise,
    write_outputs,
)

RECORD = BenchmarkRecord(
    id="spider/dev/0000",
    source="spider",
    licence="CC BY-SA 4.0",
    schema="spider_concert_singer",
    question="How many singers do we have?",
    expected_sql="SELECT count(*) FROM singer",
    ordered=False,
    patterns=(),
    expected_rows=((6,),),
)
REJECTED = RejectedQuestion(
    "spider/dev/0001",
    "concert_singer",
    "q?",
    "select max(a), b from t",
    "select max(a), b from t",
    "loose GROUP BY",
    'column "t.b" must appear in the GROUP BY clause',
)


def test_question_id_pads_index() -> None:
    assert question_id(42) == "spider/dev/0042"


@pytest.mark.parametrize(
    ("reason", "category"),
    [
        ('column "x" must appear in the GROUP BY clause or ...', "loose GROUP BY"),
        ("operator does not exist: text = integer", "text compared with number"),
        ("function avg(text) does not exist", "text compared with number"),
        ("canceling statement due to statement timeout", "timeout"),
        ('syntax error at or near "WHERE"', "other"),
    ],
)
def test_categorise(reason: str, category: str) -> None:
    assert categorise(reason) == category


def test_review_note_flags_likely_ties() -> None:
    sql = "SELECT a FROM t ORDER BY b LIMIT 1"
    assert review_note(sql, "differs", True) == (
        "likely a tie under ORDER BY ... LIMIT: differs"
    )
    assert review_note(sql, None, True) is None
    assert review_note("SELECT a FROM t", "differs", False) == "differs"


def test_run_on_sqlite_returns_rows(tmp_path: Path) -> None:
    path = tmp_path / "db.sqlite"
    connection = sqlite3.connect(path)
    connection.executescript("CREATE TABLE t (a int); INSERT INTO t VALUES (1), (2);")
    connection.commit()
    connection.close()
    assert run_on_sqlite(path, "SELECT a FROM t ORDER BY a") == [(1,), (2,)]
    with pytest.raises(sqlite3.OperationalError):
        run_on_sqlite(path, "SELECT nope FROM t")


def test_run_on_sqlite_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        run_on_sqlite(tmp_path / "absent.sqlite", "SELECT 1")


def test_write_outputs_round_trips(tmp_path: Path) -> None:
    result = ConversionResult((RECORD,), (REJECTED,))
    records_path, rejected_path = write_outputs(result, tmp_path / "out")
    assert load_benchmark(records_path) == [RECORD]
    rejected = [json.loads(line) for line in rejected_path.read_text().splitlines()]
    assert rejected[0]["category"] == "loose GROUP BY"
    assert set(rejected[0]) == {
        "id",
        "db_id",
        "question",
        "sqlite_sql",
        "postgres_sql",
        "category",
        "reason",
    }


def test_summarise_gives_shares_and_categories() -> None:
    reviewed = BenchmarkRecord(**{**RECORD.__dict__, "needs_review": "differs"})
    result = ConversionResult((RECORD, reviewed, RECORD), (REJECTED,))
    assert summarise(result) == (
        "dev questions: 4\n"
        "records: 3 (75.0%)\n"
        "  of which needs_review: 1 (25.0%)\n"
        "rejected: 1 (25.0%)\n"
        "  loose GROUP BY: 1"
    )


def test_summarise_of_nothing() -> None:
    assert summarise(ConversionResult((), ())).startswith("dev questions: 0")
