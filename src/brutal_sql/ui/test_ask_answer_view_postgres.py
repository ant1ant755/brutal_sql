"""Definition of done for ANT-109: the Ask page on joins_shop, real model.

Runs the real page with AppTest against the Docker Postgres and the MiniLM
model, at caps 2/1/0/0 (at the page's default caps, "latest 2 orders per
customer" is cannot_answer, see ANT-107). Generated SQL runs as the
least-privilege reader (ui/conftest.py grants it joins_shop). Never
skipped: start the database with `docker compose up -d`.
"""

from pathlib import Path

import pytest
from sqlalchemy import create_engine
from streamlit.testing.v1 import AppTest

from brutal_sql.candidates import Caps
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.read_only_settings import read_only_settings_from_environment
from brutal_sql.flow.answer_question import ANSWERED, CANNOT_ANSWER
from brutal_sql.flow.run_answer import run_answer
from brutal_sql.flow.size_estimate import MAX_CANDIDATES
from brutal_sql.flow.test_golden_count_postgres import ANNOTATIONS_FILE
from brutal_sql.sql import FilledQuery
from brutal_sql.ui import ask_page, generated_sql
from brutal_sql.ui.test_ask_page import open_page

pytestmark = pytest.mark.postgres

CAPS = Caps(2, 1, 0, 0, MAX_CANDIDATES)
LATEST_2 = "latest 2 orders per customer"
LATEST_2_BY_HAND = """SELECT id FROM (
    SELECT o.id, ROW_NUMBER() OVER (
        PARTITION BY o.customer_id ORDER BY o.ordered_at DESC, o.id) AS rn
    FROM joins_shop.orders AS o) AS t
WHERE rn <= 2 ORDER BY id"""
SLOW = FilledQuery("SELECT pg_sleep(5)")
SECRET_SHOWN = "the page must not show the database username or password"
PAGE_TIMEOUT = 120


@pytest.fixture(scope="module")
def work_folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One work folder per module, so the schema is prepared once."""
    return tmp_path_factory.mktemp("ant109")


def asked(question: str, folder: Path) -> AppTest:
    """The page after asking question on joins_shop at CAPS with MiniLM."""
    page = open_page()
    page.text_input(key="ask_schema").input("joins_shop")
    page.text_input(key="ask_annotations").input(str(ANNOTATIONS_FILE))
    page.text_input(key="ask_work_folder").input(str(folder))
    for name, value in zip(CAPS._fields[:4], CAPS):
        page.number_input(key=f"ask_{name}").set_value(value)
    page.text_input(key="ask_question").input(question)
    page.button(key="ask").click()
    return page.run(timeout=PAGE_TIMEOUT)


def by_hand(settings: ConnectionSettings) -> list[int]:
    """The order ids of the latest 2 orders per customer, by hand."""
    engine = create_engine(settings.to_sqlalchemy_url())
    try:
        with engine.connect() as connection:
            return [row[0] for row in connection.exec_driver_sql(LATEST_2_BY_HAND)]
    finally:
        engine.dispose()


def assert_no_credentials(page: AppTest, *settings: ConnectionSettings) -> None:
    """Fail, printing nothing secret, if the page shows a user or password.

    The database is named as host:port/database, and the local database may
    share its name with the user, so that part is left out of the check.
    """
    shown = " ".join(
        str(element.value)
        for kind in ("error", "code", "text", "table", "warning", "info")
        for element in getattr(page, kind)
    )
    for each in settings:
        rest = shown.replace(each.describe_database(), "")
        leaked = any(
            secret and secret in rest for secret in (each.username, each.password)
        )
        assert not leaked, SECRET_SHOWN


def test_latest_2_orders_per_customer_shows_top_n_sql_rows_and_a_3_step_trail(
    joins_shop_schema: ConnectionSettings, work_folder: Path
) -> None:
    page = asked(LATEST_2, work_folder)
    assert not page.error and not page.exception
    assert page.metric[0].value == ANSWERED
    sql = page.code[0].value
    assert "ROW_NUMBER() OVER (PARTITION BY" in sql and "%(value1)s" in sql
    values = page.table[1].value.to_dict("records")
    assert values == [{"Placeholder": "%(value1)s", "Value": "2"}]
    rows = page.table[2].value.to_dict("records")
    assert sorted(row["id (2)"] for row in rows) == by_hand(joins_shop_schema)
    steps = [element.value for element in page.text]
    assert len(steps) == 3, steps
    assert steps[0].startswith("1. base: ")
    assert steps[1] == '2. operator: top_n_per_group from "latest 2", "per customer"'
    assert steps[2].startswith("3. final: ") and "latest 2 per customer" in steps[2]
    assert_no_credentials(page, joins_shop_schema)


def test_an_unrelated_question_shows_cannot_answer_with_3_hints(
    joins_shop_schema: ConnectionSettings, work_folder: Path
) -> None:
    page = asked("what is the weather today", work_folder)
    assert not page.error and not page.exception
    assert page.metric[0].value == CANNOT_ANSWER
    assert page.warning[0].value.startswith("Cannot answer: no candidate above 0.3")
    lines = page.text[0].value.splitlines()
    assert [line[:2] for line in lines if line[0].isdigit()] == ["1.", "2.", "3."]
    assert not page.code and not page.dataframe and len(page.table) == 1
    assert not [button for button in page.button if button.key == "ask_run"]


def test_a_timeout_shows_the_error_message_not_a_stack_trace(
    joins_shop_schema: ConnectionSettings,
    work_folder: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The answer's run is swapped for a real slow query with a 0.2 s timeout."""

    def slow(schema: str, query: FilledQuery, **options: object) -> object:
        return run_answer(schema, SLOW, timeout_seconds=0.2, **options)

    monkeypatch.setattr(generated_sql, "run_answer", slow)
    page = asked(LATEST_2, work_folder)
    assert not page.exception
    message = page.error[0].value
    assert message.startswith("The query failed: ") and "0.2 s statement timeout" in (
        message
    )
    assert "Traceback" not in message and len(page.text) == 3
    assert_no_credentials(page, joins_shop_schema)


def test_previews_run_as_the_reader_not_the_admin(
    joins_shop_schema: ConnectionSettings,
) -> None:
    reader = read_only_settings_from_environment("joins_shop")
    assert reader is not None, "the read-only user must be set in .env"
    columns, rows = generated_sql.preview_rows(
        "joins_shop", "SELECT current_user AS name, count(*) FROM joins_shop.orders"
    )
    as_reader = rows[0][0] == reader.username
    as_admin = rows[0][0] == joins_shop_schema.username
    assert as_reader, "the preview must run as the reader"
    assert not as_admin, "the preview must never run as the admin"
    assert rows[0][1] == 3 and columns == ["name", "count"]


def test_the_page_answers_with_the_operators() -> None:
    assert ask_page.answer is ask_page.answer_with_operators
