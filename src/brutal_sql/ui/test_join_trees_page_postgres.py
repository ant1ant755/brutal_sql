"""Definition of done for ANT-46: the "Join trees" page on joins_shop.

Runs the real page with AppTest against the Docker Postgres. Never skipped:
start the database with `docker compose up -d`.
"""

import pytest
from streamlit.testing.v1 import AppTest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.test_golden_count_postgres import ANNOTATIONS_FILE
from brutal_sql.ui.test_join_trees_page import RUN_TIMEOUT, open_page

pytestmark = pytest.mark.postgres


def show(page: AppTest, annotations: str, left_out: str) -> AppTest:
    """Ask for joins_shop with max_tables 5 and the given extra inputs."""
    page.text_input(key="schema").input("joins_shop")
    page.number_input(key="max_tables").set_value(5)
    page.text_input(key="annotations").input(annotations)
    page.text_input(key="left_out").input(left_out)
    page.button(key="show").click()
    return page.run(timeout=RUN_TIMEOUT)


def test_page_shows_316_for_the_e_commerce_tables(
    joins_shop_schema: ConnectionSettings,
) -> None:
    page = show(open_page(), str(ANNOTATIONS_FILE), "employee")
    assert not page.error and not page.exception
    assert page.metric[0].value == "316"
    assert len(page.code) == 316
    assert page.table, "the count table should be shown"


def test_incomplete_ontology_shows_the_error_and_no_trees(
    joins_shop_schema: ConnectionSettings,
) -> None:
    page = show(open_page(), "", "")
    message = page.error[0].value
    assert "is not ready" in message and "has no table type" in message
    assert not page.code and not page.metric and not page.expander


def test_no_credentials_on_the_page(joins_shop_schema: ConnectionSettings) -> None:
    page = show(open_page(), "", "")
    shown = " ".join(str(element.value) for element in page.error)
    # The database may be named after the local user; naming it as
    # host:port/database is allowed, so drop that before looking for secrets.
    shown = shown.replace(joins_shop_schema.describe_database(), "<database>")
    assert "<database>" in shown, "the error should name the database"
    secrets = [joins_shop_schema.username, joins_shop_schema.password]
    assert not any(
        secret and secret in shown for secret in secrets
    ), "the page must not show the database username or password"
