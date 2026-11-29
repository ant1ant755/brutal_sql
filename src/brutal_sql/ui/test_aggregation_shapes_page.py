"""AppTest UI tests for the "Aggregation shapes" page, with loading faked."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.errors import ProcessingError
from brutal_sql.flow import generate_aggregation_shapes
from brutal_sql.flow.test_aggregation_shapes import keyed_graph
from brutal_sql.graph import Graph
from brutal_sql.ui import aggregation_shapes_page, join_trees_page

PAGE_PATH = Path(__file__).parents[1] / "pages" / "2_Aggregation_shapes.py"
SETTINGS = ConnectionSettings(
    host="127.0.0.1", port=5432, database="db", schema_name="shop"
)
RUN_TIMEOUT = 30


def open_page() -> AppTest:
    """Run the page once and return it."""
    return AppTest.from_file(str(PAGE_PATH)).run(timeout=RUN_TIMEOUT)


def submit(page: AppTest, schema: str) -> AppTest:
    """Fill in the schema, press "Show" and rerun (max_tables 2, caps 1/1)."""
    page.text_input(key="agg_schema").input(schema)
    page.button(key="agg_show").click()
    return page.run(timeout=RUN_TIMEOUT)


@pytest.fixture
def fake_loading(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Fake the settings and graph loading; record each loaded schema."""
    calls: list[str] = []

    def fake_load(settings: ConnectionSettings, path: object, left_out: list) -> Graph:
        calls.append(settings.schema_name)
        return keyed_graph()

    monkeypatch.setattr(
        join_trees_page, "connection_settings_from_environment", lambda s: SETTINGS
    )
    monkeypatch.setattr(join_trees_page, "load_join_graph", fake_load)
    return calls


def test_the_page_shows_its_title_and_inputs() -> None:
    page = open_page()
    assert page.title[0].value == aggregation_shapes_page.PAGE_TITLE
    assert page.number_input(key="max_groupby").value == 1
    assert page.number_input(key="max_aggs").value == 1
    assert not page.exception and not page.error and not page.code


def test_nothing_loads_until_show_is_pressed(fake_loading: list) -> None:
    page = open_page()
    page.text_input(key="agg_schema").input("shop").run(timeout=RUN_TIMEOUT)
    assert fake_loading == [] and not page.code


def test_an_empty_schema_asks_for_one(fake_loading: list) -> None:
    page = submit(open_page(), "  ")
    assert page.info[0].value == "Enter a schema name."
    assert fake_loading == [] and not page.code


def test_the_first_tree_lists_its_shapes_with_sql(fake_loading: list) -> None:
    page = submit(open_page(), "shop")
    assert fake_loading == ["shop"]
    assert not page.error and not page.exception
    graph = keyed_graph()
    first = aggregation_shapes_page.check_candidate_limit(graph, 2, 1, 1)[0]
    expected = len(generate_aggregation_shapes(graph, first, 1, 1))
    assert page.metric[1].value == str(expected)
    assert len(page.code) == expected
    assert all(
        block.language == "sql" and "SELECT" in block.value for block in page.code
    )


def test_a_loading_error_is_shown_with_no_shapes(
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


def test_a_run_over_the_limit_shows_the_error(
    fake_loading: list, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(aggregation_shapes_page, "CANDIDATE_LIMIT", 1)
    page = submit(open_page(), "shop")
    assert "over max_candidates 1" in page.error[0].value
    assert not page.code and not page.exception
