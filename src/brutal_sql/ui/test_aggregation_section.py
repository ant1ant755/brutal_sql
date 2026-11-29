"""AppTest tests for the aggregation section of the "Join trees" page.

The schema loading is faked with the roled shop graph, so no database is
needed; a failing query is faked at the engine.
"""

import pytest
from sqlalchemy.exc import SQLAlchemyError
from streamlit.testing.v1 import AppTest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import check_candidate_limit, generate_aggregation_shapes
from brutal_sql.flow.test_aggregation_shapes import keyed_graph
from brutal_sql.graph import Graph
from brutal_sql.ui import aggregation_section, join_trees_page
from brutal_sql.ui.test_join_trees_page import RUN_TIMEOUT, SETTINGS, open_page, submit

FAKE_USER, FAKE_PASSWORD = "FAKE_USER_3K9", "FAKE_PASS_7W2"


@pytest.fixture
def roled_loading(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fake the schema loading with the roled, keyed shop graph."""

    def fake_load(settings: ConnectionSettings, path: object, left_out: list) -> Graph:
        return keyed_graph()

    monkeypatch.setattr(
        join_trees_page, "connection_settings_from_environment", lambda s: SETTINGS
    )
    monkeypatch.setattr(join_trees_page, "load_join_graph", fake_load)


def choose_tree(page: AppTest, index: int) -> AppTest:
    """Choose the tree at index in the aggregation selector and rerun."""
    page.selectbox(key="agg_tree").set_value(index)
    return page.run(timeout=RUN_TIMEOUT)


def test_no_shapes_until_a_tree_is_chosen(roled_loading: None) -> None:
    page = submit(open_page(), "shop", max_tables=2)
    assert not page.error and not page.exception
    assert page.selectbox(key="agg_tree").value is None
    assert page.metric[1].label == "Total aggregation shapes"
    assert len(page.metric) == 2, "no tree metric before a tree is chosen"


def test_a_chosen_tree_lists_its_shapes(roled_loading: None) -> None:
    page = submit(open_page(), "shop", max_tables=2)
    join_code = len(page.code)
    page = choose_tree(page, 0)
    graph = keyed_graph()
    tree = check_candidate_limit(graph, 2, 1, 1)[0]
    expected = len(generate_aggregation_shapes(graph, tree, 1, 1))
    assert page.metric[2].value == str(expected)
    assert len(page.code) == join_code + expected
    assert not page.error and not page.exception


def test_a_run_over_the_limit_shows_the_error(
    roled_loading: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(aggregation_section, "CANDIDATE_LIMIT", 1)
    page = submit(open_page(), "shop", max_tables=2)
    assert "over max_candidates 1" in page.error[0].value
    assert len(page.metric) == 1 and not page.exception


class FailingEngine:
    """An engine whose connection fails with the fake credentials in the text."""

    def connect(self) -> None:
        raise SQLAlchemyError(f"login failed for {FAKE_USER} with {FAKE_PASSWORD}")

    def dispose(self) -> None:
        return None


FAKE_SETTINGS = ConnectionSettings(
    "127.0.0.1", 5432, "db", "shop", username=FAKE_USER, password=FAKE_PASSWORD
)


def test_a_failed_query_shows_a_masked_error(
    roled_loading: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        aggregation_section,
        "connection_settings_from_environment",
        lambda s: FAKE_SETTINGS,
    )
    monkeypatch.setattr(
        aggregation_section, "create_engine", lambda url: FailingEngine()
    )
    page = choose_tree(submit(open_page(), "shop", max_tables=2), 0)
    page.button(key="agg_run").click()
    page = page.run(timeout=RUN_TIMEOUT)
    shown = " ".join(str(element.value) for element in page.error)
    assert "The query failed" in shown, "the failure should be shown"
    leaked = FAKE_USER in shown or FAKE_PASSWORD in shown
    assert not leaked, "the page must not show the database username or password"
    assert not page.dataframe and not page.exception


def test_plural_labels() -> None:
    assert aggregation_section.plural(1, "shape") == "1 shape"
    assert aggregation_section.plural(0, "group column") == "0 group columns"
