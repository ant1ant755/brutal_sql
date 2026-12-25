"""Unit tests for generated_sql: pages run SQL only through run_answer.

run_answer is faked, or stopped before it connects (no read-only user, or
a closed port), so no database is needed.
"""

from pathlib import Path
from unittest.mock import patch

import pytest

from brutal_sql.db.read_only_query import QueryRows, QueryTimeoutError
from brutal_sql.db.read_only_settings import (
    READ_ONLY_PASSWORD_KEY,
    READ_ONLY_USER_KEY,
)
from brutal_sql.sql import FilledQuery
from brutal_sql.ui import generated_sql

FAKE_USER, FAKE_PASSWORD = "FAKE_READER_8Q1", "FAKE_SECRET_4Z7"
SECRET_SHOWN = "the page must not show the database username or password"


class RecordingRunner:
    """A fake run_answer that records its calls and returns set rows."""

    def __init__(self, result: QueryRows) -> None:
        self.result = result
        self.calls: list[tuple] = []

    def __call__(
        self, schema: str, query: FilledQuery, **options: object
    ) -> QueryRows:
        self.calls.append((schema, query, options))
        return self.result


@pytest.fixture
def no_reader(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """No read-only user set: an empty .env and no reader keys in os.environ."""
    empty = tmp_path / "empty.env"
    empty.write_text("")
    monkeypatch.setattr(generated_sql, "READER_ENV_FILE", empty)
    monkeypatch.delenv(READ_ONLY_USER_KEY, raising=False)
    monkeypatch.delenv(READ_ONLY_PASSWORD_KEY, raising=False)
    return empty


def failure_shown(schema: str, query: FilledQuery) -> str:
    """Run query through run_generated (it must fail); return the error shown."""
    with patch.object(generated_sql.st, "error") as shown:
        assert generated_sql.run_generated(schema, query, 5) is None
    return shown.call_args.args[0]


def test_run_generated_goes_through_run_answer_as_the_reader(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = RecordingRunner(QueryRows(("id",), ((1,),)))
    monkeypatch.setattr(generated_sql, "run_answer", runner)
    query = FilledQuery("SELECT id FROM s.t WHERE id = %(v)s", {"v": 1})
    assert generated_sql.run_generated("s", query, 7) == runner.result
    schema, sent, options = runner.calls[0]
    assert (schema, sent) == ("s", query)
    assert options == {"env_file": generated_sql.READER_ENV_FILE, "row_limit": 7}


def test_preview_rows_runs_the_template_with_no_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = RecordingRunner(QueryRows(("a", "b"), ((1, 2), (3, 4))))
    monkeypatch.setattr(generated_sql, "run_answer", runner)
    assert generated_sql.preview_rows("s", "SELECT 1") == (["a", "b"], [(1, 2), (3, 4)])
    _, query, options = runner.calls[0]
    assert query == FilledQuery("SELECT 1") and query.parameters == {}
    assert options["row_limit"] == generated_sql.PREVIEW_ROW_LIMIT


def test_no_reader_shows_the_setup_error_and_never_runs(no_reader: Path) -> None:
    message = failure_shown("s", FilledQuery("SELECT 1"))
    assert message.startswith(f"{generated_sql.RUN_FAILED}: answers run only as")
    assert READ_ONLY_USER_KEY in message and "read_only_user" in message


def test_a_timeout_is_shown_as_a_failed_query(monkeypatch: pytest.MonkeyPatch) -> None:
    def time_out(schema: str, query: FilledQuery, **options: object) -> None:
        raise QueryTimeoutError("the query on h:1/d was stopped after the 10 s")

    monkeypatch.setattr(generated_sql, "run_answer", time_out)
    message = failure_shown("s", FilledQuery("SELECT 1"))
    assert message == "The query failed: the query on h:1/d was stopped after the 10 s"


def test_a_preview_that_fails_returns_none(no_reader: Path) -> None:
    with patch.object(generated_sql.st, "error"):
        assert generated_sql.preview_rows("s", "SELECT 1") is None


def test_a_database_that_is_down_names_no_credentials(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env = tmp_path / "down.env"
    env.write_text(
        "POSTGRES_HOST=127.0.0.1\nPOSTGRES_PORT=1\nPOSTGRES_DB=nowhere\n"
        "POSTGRES_USER=admin_x\nPOSTGRES_PASSWORD=admin_y\n"
        f"{READ_ONLY_USER_KEY}={FAKE_USER}\n{READ_ONLY_PASSWORD_KEY}={FAKE_PASSWORD}\n"
    )
    for key in ("HOST", "PORT", "DB", "USER", "PASSWORD"):
        monkeypatch.delenv(f"POSTGRES_{key}", raising=False)
    monkeypatch.delenv(READ_ONLY_USER_KEY, raising=False)
    monkeypatch.delenv(READ_ONLY_PASSWORD_KEY, raising=False)
    monkeypatch.setattr(generated_sql, "READER_ENV_FILE", env)
    message = failure_shown("s", FilledQuery("SELECT 1"))
    assert message.startswith(generated_sql.RUN_FAILED)
    assert "127.0.0.1:1/nowhere" in message
    leaked = any(secret in message for secret in (FAKE_USER, FAKE_PASSWORD, "admin_y"))
    assert not leaked, SECRET_SHOWN


def test_records_of_keeps_columns_that_share_a_name() -> None:
    records = generated_sql.records_of(("id", "name", "id"), [(1, "a", 2)])
    assert records == [{"id (1)": 1, "name": "a", "id (3)": 2}]


def test_records_of_no_rows_is_empty() -> None:
    assert generated_sql.records_of(("id",), []) == []
