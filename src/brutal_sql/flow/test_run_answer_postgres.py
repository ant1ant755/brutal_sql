"""run_answer runs a generated answer as the read-only user (ANT-125 DoD 1).

Uses the local Docker Postgres only. Never skipped: start the database with
`docker compose up -d`.
"""

import logging

import pytest

from brutal_sql.candidates import build_candidates
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.least_privilege import ReadOnlyUserError
from brutal_sql.db.read_only_query import run_read_only
from brutal_sql.db.read_only_settings import (
    READ_ONLY_PASSWORD_KEY,
    READ_ONLY_USER_KEY,
)
from brutal_sql.db.test_least_privilege_postgres import (  # noqa: F401 (fixture)
    SECRET_MESSAGE,
    assert_no_credentials,
    reader_settings,
)
from brutal_sql.flow.run_answer import run_answer
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.sql import FilledQuery

pytestmark = pytest.mark.postgres


def test_the_answer_runs_as_the_reader_with_bound_values(
    reader_settings: ConnectionSettings,  # noqa: F811
    joins_shop_schema: ConnectionSettings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    query = FilledQuery(
        "SELECT current_user = %(reader)s, current_user = %(admin)s, "
        "(SELECT name FROM joins_shop.customer WHERE id = %(id)s)",
        {
            "reader": reader_settings.username,
            "admin": joins_shop_schema.username,
            "id": 1,
        },
    )
    with caplog.at_level(logging.DEBUG):
        result = run_answer("joins_shop", query)
    assert result.rows == ((True, False, "Alice"),)
    assert_no_credentials(caplog.text, reader_settings, joins_shop_schema)


def test_a_failing_answer_names_no_credential(
    reader_settings: ConnectionSettings,  # noqa: F811
) -> None:
    with pytest.raises(Exception) as raised:
        run_answer("joins_shop", FilledQuery("SELECT pg_read_file('/etc/hostname')"))
    assert "SQLSTATE 42501" in str(raised.value), "a missing privilege should stop it"
    assert_no_credentials(str(raised.value), reader_settings)


def test_an_admin_set_as_the_reader_is_refused(
    joins_shop_schema: ConnectionSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(READ_ONLY_USER_KEY, joins_shop_schema.username or "")
    monkeypatch.setenv(READ_ONLY_PASSWORD_KEY, joins_shop_schema.password or "")
    with pytest.raises(ReadOnlyUserError, match="SUPERUSER") as raised:
        run_answer("joins_shop", FilledQuery("SELECT 1"))
    if SECRET_MESSAGE and joins_shop_schema.password in str(raised.value):
        pytest.fail(SECRET_MESSAGE, pytrace=False)


def test_generated_candidates_run_as_the_reader_with_the_admin_rows(
    reader_settings: ConnectionSettings,  # noqa: F811
    joins_shop_schema: ConnectionSettings,
) -> None:
    """The schema is read as the admin; the generated SQL runs as the reader."""
    graph = annotated_shop(joins_shop_schema)
    candidates = [
        candidate
        for candidate in build_candidates(graph, 2, 1, 0, 0)
        if not candidate.slots
    ][:5]
    assert candidates, "the shop should have runnable candidates"
    for candidate in candidates:
        query = FilledQuery(candidate.sql_template)
        as_admin = run_read_only(joins_shop_schema, query.sql)
        assert run_answer("joins_shop", query) == as_admin, candidate.candidate_id
