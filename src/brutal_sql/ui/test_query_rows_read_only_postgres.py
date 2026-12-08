"""query_rows runs exactly one SELECT, read only (ANT-78 review rounds 1 and 2).

The Ask page runs SQL read from the work folder's candidates file, so SQL
that writes must never commit: a string holding several statements (e.g.
"...; COMMIT; INSERT ...") is refused by the extended query protocol, and a
single statement that writes is refused by the read-only transaction.
Never skipped: start the database with `docker compose up -d`.
"""

from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, text

from brutal_sql.candidates import Candidate
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.answer_question import ANSWERED
from brutal_sql.scoring.test_embedder import FakeEncoder
from brutal_sql.ui import aggregation_section, ask_page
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
    """Run sql through query_rows; return the error it showed (it must fail)."""
    with patch.object(aggregation_section.st, "error") as shown:
        assert aggregation_section.query_rows("joins_shop", sql) is None
    return shown.call_args.args[0]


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


def test_a_select_returns_its_first_rows(
    joins_shop_schema: ConnectionSettings,
) -> None:
    rows = aggregation_section.query_rows(
        "joins_shop", "SELECT id FROM joins_shop.customer"
    )
    assert rows == (["id"], [(1,), (2,), (3,)])


def test_a_single_select_that_writes_is_refused_read_only(
    writing_function: ConnectionSettings,
) -> None:
    before = customer_ids(writing_function)
    message = refused_message("SELECT joins_shop.add_customer()")
    assert "read-only transaction" in message
    assert_no_credentials(message, writing_function)
    assert customer_ids(writing_function) == before


def test_commit_then_insert_is_refused_and_writes_nothing(
    joins_shop_schema: ConnectionSettings,
) -> None:
    before = customer_ids(joins_shop_schema)
    message = refused_message(COMMIT_THEN_INSERT)
    assert message.startswith("The query failed")
    assert_no_credentials(message, joins_shop_schema)
    assert customer_ids(joins_shop_schema) == before


def test_breaking_out_of_the_wrapper_is_refused_and_writes_nothing(
    joins_shop_schema: ConnectionSettings,
) -> None:
    before = customer_ids(joins_shop_schema)
    message = refused_message(ASK_WRAPPER_BREAKOUT)
    assert "cannot insert multiple commands into a prepared statement" in message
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
