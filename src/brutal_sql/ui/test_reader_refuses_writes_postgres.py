"""Generated SQL that writes is refused on the reader path (ANT-78, ANT-129).

The pages run SQL read from the work folder's candidates file, so SQL that
writes must never commit. Every page runs it through generated_sql, as the
least-privilege reader (ui/conftest.py grants it joins_shop): a string
holding several statements (e.g. "...; COMMIT; INSERT ...") is refused, and
a single SELECT that writes is refused too. Never skipped: start the
database with `docker compose up -d`.
"""

from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, text

from brutal_sql.candidates import Candidate
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.read_only_settings import read_only_settings_from_environment
from brutal_sql.flow.answer_question import ANSWERED
from brutal_sql.scoring.test_embedder import FakeEncoder
from brutal_sql.ui import ask_page, generated_sql
from brutal_sql.ui.test_ask_page import RUN_TIMEOUT, answer_of, ask, fake_flow
from brutal_sql.ui.test_ask_page import open_page as open_ask_page

pytestmark = pytest.mark.postgres

COMMIT_THEN_INSERT = (
    "SELECT 1; COMMIT; INSERT INTO joins_shop.customer VALUES (99, 'Eve', 'NL')"
)
ASK_WRAPPER_BREAKOUT = (
    "SELECT 1) AS q; COMMIT; "
    "INSERT INTO joins_shop.customer VALUES (98, 'Eve', 'NL'); SELECT (1"
)
WRITING_FUNCTION = """CREATE OR REPLACE FUNCTION joins_shop.add_customer()
    RETURNS integer LANGUAGE sql AS
    $$ INSERT INTO joins_shop.customer VALUES (97, 'Eve', 'NL') RETURNING id $$"""


def run_sql(settings: ConnectionSettings, sql: str) -> list[tuple]:
    """Run sql on the local test database in its own committed transaction."""
    engine = create_engine(settings.to_sqlalchemy_url())
    try:
        with engine.begin() as connection:
            result = connection.execute(text(sql))
            return [tuple(row) for row in result] if result.returns_rows else []
    finally:
        engine.dispose()


def customer_ids(settings: ConnectionSettings) -> list[int]:
    rows = run_sql(settings, "SELECT id FROM joins_shop.customer ORDER BY id")
    return [row[0] for row in rows]


def refused_message(sql: str) -> str:
    """Run sql through preview_rows as the reader; return the error it showed."""
    with patch.object(generated_sql.st, "error") as shown:
        assert generated_sql.preview_rows("joins_shop", sql) is None
    return shown.call_args.args[0]


def assert_no_secret_shown(message: str, admin: ConnectionSettings) -> None:
    """Neither the admin's nor the reader's username or password is in message.

    The database is named by host, port and name, which may contain a user
    name (e.g. database brutal_sql_wt1, user brutal_sql), so it is cut first.
    """
    reader = read_only_settings_from_environment("joins_shop")
    assert reader is not None, "the read-only user should be set in .env"
    rest = message.replace(admin.describe_database(), "")
    assert_no_credentials(rest, admin)
    assert_no_credentials(rest, reader)


def assert_no_credentials(message: str, settings: ConnectionSettings) -> None:
    secrets = (settings.username, settings.password)
    assert not any(secret in message for secret in secrets), "credentials shown"


@pytest.fixture
def writing_function(
    joins_shop_schema: ConnectionSettings,
) -> Iterator[ConnectionSettings]:
    """A function that inserts a customer, dropped after the test."""
    run_sql(joins_shop_schema, WRITING_FUNCTION)
    yield joins_shop_schema
    run_sql(joins_shop_schema, "DROP FUNCTION joins_shop.add_customer()")


def test_a_select_runs_as_the_reader_and_returns_its_rows(
    joins_shop_schema: ConnectionSettings,
) -> None:
    rows = generated_sql.preview_rows(
        "joins_shop", "SELECT id FROM joins_shop.customer ORDER BY id"
    )
    assert rows == (["id"], [(1,), (2,), (3,)])


def test_a_select_that_calls_a_writing_function_is_refused(
    writing_function: ConnectionSettings,
) -> None:
    before = customer_ids(writing_function)
    message = refused_message("SELECT joins_shop.add_customer()")
    assert message.startswith(generated_sql.RUN_FAILED)
    assert_no_secret_shown(message, writing_function)
    assert customer_ids(writing_function) == before


@pytest.mark.parametrize(
    "sql",
    [
        COMMIT_THEN_INSERT.replace("(99,", "(94,"),
        ASK_WRAPPER_BREAKOUT.replace("(98,", "(93,"),
    ],
)
def test_several_statements_are_refused_on_the_reader_path(
    joins_shop_schema: ConnectionSettings, sql: str
) -> None:
    before = customer_ids(joins_shop_schema)
    message = refused_message(sql)
    assert message.startswith(generated_sql.RUN_FAILED)
    assert_no_secret_shown(message, joins_shop_schema)
    assert customer_ids(joins_shop_schema) == before


@pytest.mark.parametrize(
    "template",
    [
        COMMIT_THEN_INSERT.replace("(99,", "(96,"),
        ASK_WRAPPER_BREAKOUT.replace("(98,", "(95,"),
    ],
)
def test_the_ask_page_refuses_a_tampered_candidate(
    joins_shop_schema: ConnectionSettings,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    template: str,
) -> None:
    tampered = Candidate(
        "customer/v0/r:customer",
        "customers.",
        template,
        (),
        "customer",
        "",
        ("customer.id",),
    )
    monkeypatch.setattr(ask_page, "DEFAULT_WORK_FOLDER", tmp_path / "work")
    monkeypatch.setattr(ask_page, "load_encoder", FakeEncoder)
    fake_flow(monkeypatch, answer_of(ANSWERED, tampered))
    before = customer_ids(joins_shop_schema)
    page = ask(open_ask_page(), "customers", schema="joins_shop")
    page.button(key="ask_run").click()
    page = page.run(timeout=RUN_TIMEOUT)
    assert page.error[0].value.startswith("The query failed")
    assert not page.dataframe and not page.exception
    assert customer_ids(joins_shop_schema) == before
