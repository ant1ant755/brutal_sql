"""run_answer refuses before any database work (ANT-125); no database."""

from pathlib import Path

import pytest

from brutal_sql.db.read_only_settings import (
    READ_ONLY_PASSWORD_KEY,
    READ_ONLY_USER_KEY,
    ReadOnlyConnectionNotConfiguredError,
)
from brutal_sql.errors import ProcessingError
from brutal_sql.flow import run_answer as run_answer_module
from brutal_sql.flow.run_answer import run_answer
from brutal_sql.sql import FilledQuery

ADMIN_ENV = (
    "POSTGRES_DB=shopdb\nPOSTGRES_USER=admin-test-user\n"
    "POSTGRES_PASSWORD=admin-test-secret\n"
)
QUERY = FilledQuery("SELECT 1")


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (READ_ONLY_USER_KEY, READ_ONLY_PASSWORD_KEY):
        monkeypatch.delenv(key, raising=False)


def no_database(*args: object, **kwargs: object) -> None:
    raise AssertionError("no database work was expected")


@pytest.mark.parametrize("query", ["SELECT 1", None])
def test_query_must_be_a_filled_query(query: object, tmp_path: Path) -> None:
    with pytest.raises(ProcessingError, match="FilledQuery"):
        run_answer("shop", query, env_file=tmp_path / ".env")


def test_an_unconfigured_read_only_connection_runs_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(ADMIN_ENV)
    monkeypatch.setattr(run_answer_module, "require_least_privilege", no_database)
    monkeypatch.setattr(run_answer_module, "run_read_only", no_database)
    with pytest.raises(ReadOnlyConnectionNotConfiguredError) as raised:
        run_answer("shop", QUERY, env_file=env_file)
    message = str(raised.value)
    assert READ_ONLY_USER_KEY in message and READ_ONLY_PASSWORD_KEY in message
    leaked = "admin-test-user" in message or "admin-test-secret" in message
    assert not leaked, "the error must not hold a database username or password"


def test_a_configured_connection_is_checked_then_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        ADMIN_ENV + f"{READ_ONLY_USER_KEY}=reader-x\n{READ_ONLY_PASSWORD_KEY}=pw-x\n"
    )
    steps: list[str] = []

    def run(settings: object, sql: str, parameters: dict, **options: object) -> str:
        steps.append(f"run {sql} {parameters} {sorted(options)}")
        return "rows"

    monkeypatch.setattr(
        run_answer_module, "require_least_privilege", lambda s: steps.append("check")
    )
    monkeypatch.setattr(run_answer_module, "run_read_only", run)
    query = FilledQuery("SELECT %(n)s", {"n": 1})
    assert run_answer("shop", query, env_file=env_file, row_limit=5) == "rows"
    assert steps == [
        "check",
        "run SELECT %(n)s {'n': 1} ['row_limit', 'timeout_seconds']",
    ]


def test_every_call_checks_the_user_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A privilege granted after one answer is seen by the next one."""
    env_file = tmp_path / ".env"
    env_file.write_text(
        ADMIN_ENV + f"{READ_ONLY_USER_KEY}=reader-x\n{READ_ONLY_PASSWORD_KEY}=pw-x\n"
    )
    checks: list[str] = []
    monkeypatch.setattr(
        run_answer_module, "require_least_privilege", lambda s: checks.append("x")
    )
    monkeypatch.setattr(run_answer_module, "run_read_only", lambda *a, **k: "rows")
    for _ in range(3):
        run_answer("shop", QUERY, env_file=env_file)
    assert checks == ["x", "x", "x"]
