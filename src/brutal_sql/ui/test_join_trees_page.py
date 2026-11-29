"""AppTest UI tests for the "Join trees" page, with the data loading faked."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.errors import ProcessingError
from brutal_sql.flow import count_join_trees
from brutal_sql.graph import Graph
from brutal_sql.graph.test_join_tree import make_graph
from brutal_sql.ui import join_trees_page

PAGE_PATH = Path(__file__).parents[1] / "pages" / "1_Join_trees.py"
SETTINGS = ConnectionSettings(
    host="127.0.0.1", port=5432, database="db", schema_name="shop"
)
RUN_TIMEOUT = 30


def open_page() -> AppTest:
    """Run the page once and return it."""
    return AppTest.from_file(str(PAGE_PATH)).run(timeout=RUN_TIMEOUT)


def submit(page: AppTest, schema: str, max_tables: int = 2) -> AppTest:
    """Fill in the schema and max_tables, press the button and rerun."""
    page.text_input(key="schema").input(schema)
    page.number_input(key="max_tables").set_value(max_tables)
    page.button(key="show").click()
    return page.run(timeout=RUN_TIMEOUT)


@pytest.fixture
def fake_loading(monkeypatch: pytest.MonkeyPatch) -> list[tuple]:
    """Fake the settings and graph loading; record each load call."""
    calls: list[tuple] = []

    def fake_load(settings: ConnectionSettings, path: object, left_out: list) -> Graph:
        calls.append((settings.schema_name, path, left_out))
        return make_graph()

    monkeypatch.setattr(
        join_trees_page, "connection_settings_from_environment", lambda s: SETTINGS
    )
    monkeypatch.setattr(join_trees_page, "load_join_graph", fake_load)
    return calls


def test_page_shows_its_title_and_inputs_without_errors() -> None:
    page = open_page()
    assert page.title[0].value == join_trees_page.PAGE_TITLE
    assert page.number_input(key="max_tables").value == join_trees_page.DEFAULT_TABLES
    assert not page.exception and not page.error and not page.code


def test_nothing_loads_until_the_button_is_pressed(fake_loading: list) -> None:
    page = open_page()
    page.text_input(key="schema").input("shop").run(timeout=RUN_TIMEOUT)
    assert fake_loading == [] and not page.code


def test_an_empty_schema_asks_for_one(fake_loading: list) -> None:
    page = submit(open_page(), "  ")
    assert page.info[0].value == "Enter a schema name."
    assert fake_loading == [] and not page.code


def test_counts_and_sql_are_shown(fake_loading: list) -> None:
    page = submit(open_page(), "shop", max_tables=2)
    assert fake_loading == [("shop", None, [""])]
    expected = sum(row.total for row in count_join_trees(make_graph(), 2))
    assert page.metric[0].value == str(expected)
    assert len(page.code) == expected
    assert page.code and all(block.language == "sql" for block in page.code)
    assert all("SELECT" in block.value for block in page.code)
    assert not page.error and not page.exception


def test_a_loading_error_is_shown_with_no_trees(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def failing_load(*args: object) -> Graph:
        raise ProcessingError("ontology of schema 'shop' on h:1/db is not ready: x")

    monkeypatch.setattr(
        join_trees_page, "connection_settings_from_environment", lambda s: SETTINGS
    )
    monkeypatch.setattr(join_trees_page, "load_join_graph", failing_load)
    page = submit(open_page(), "shop")
    assert "is not ready" in page.error[0].value
    assert not page.code and not page.metric and not page.exception
