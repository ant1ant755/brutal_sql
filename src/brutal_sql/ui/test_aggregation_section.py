"""AppTest tests for the aggregation section of the "Join trees" page.

The schema loading is faked with the roled shop graph, so no database is
needed; a failing run is injected at the reader's driver connect, behind a
closed port.
"""

from pathlib import Path

import psycopg
import pytest
from streamlit.testing.v1 import AppTest

from brutal_sql.db import least_privilege
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.read_only_settings import (
    READ_ONLY_PASSWORD_KEY,
    READ_ONLY_USER_KEY,
)
from brutal_sql.flow import check_candidate_limit, generate_aggregation_shapes
from brutal_sql.flow.test_aggregation_shapes import keyed_graph
from brutal_sql.graph import Graph
from brutal_sql.ui import aggregation_section, generated_sql, join_trees_page
from brutal_sql.ui.test_join_trees_page import RUN_TIMEOUT, SETTINGS, open_page, submit

FAKE_USER, FAKE_PASSWORD = "FAKE_USER_3K9", "FAKE_PASS_7W2"
FAKE_ADMIN, FAKE_ADMIN_PASSWORD = "FAKE_ADMIN_5T4", "FAKE_ADMIN_PASS_2M8"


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


FAKE_HOST_PORT_DB = "127.0.0.1:1/nowhere"
"""A closed port: nothing listens there, so no database is ever reached."""


def write_down_database_env(path: Path) -> Path:
    """Write a .env whose reader has the fake secrets and a closed port."""
    path.write_text(
        "POSTGRES_HOST=127.0.0.1\nPOSTGRES_PORT=1\nPOSTGRES_DB=nowhere\n"
        f"POSTGRES_USER={FAKE_ADMIN}\nPOSTGRES_PASSWORD={FAKE_ADMIN_PASSWORD}\n"
        f"{READ_ONLY_USER_KEY}={FAKE_USER}\n{READ_ONLY_PASSWORD_KEY}={FAKE_PASSWORD}\n"
    )
    return path


@pytest.fixture
def failing_reader(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    """Point the reader at a closed port; its connect fails naming the secrets.

    Returns the users the injected connect was called with.
    """
    for key in ("HOST", "PORT", "DB", "USER", "PASSWORD"):
        monkeypatch.delenv(f"POSTGRES_{key}", raising=False)
    monkeypatch.delenv(READ_ONLY_USER_KEY, raising=False)
    monkeypatch.delenv(READ_ONLY_PASSWORD_KEY, raising=False)
    env_file = write_down_database_env(tmp_path / "down.env")
    monkeypatch.setattr(generated_sql, "READER_ENV_FILE", env_file)
    users: list[str] = []

    def failing_connect(settings: ConnectionSettings) -> None:
        users.append(str(settings.username))
        raise psycopg.OperationalError(
            f'password authentication failed for user "{FAKE_USER}" '
            f"(password {FAKE_PASSWORD})"
        )

    monkeypatch.setattr(least_privilege, "connect", failing_connect)
    return users


def test_a_failed_query_shows_a_masked_error(
    roled_loading: None, failing_reader: list[str]
) -> None:
    page = choose_tree(submit(open_page(), "shop", max_tables=2), 0)
    page.button(key="agg_run").click()
    page = page.run(timeout=RUN_TIMEOUT)
    assert len(failing_reader) == 1, "the run should try the reader's connection"
    shown = " ".join(str(element.value) for element in page.error)
    assert shown.startswith(generated_sql.RUN_FAILED), "the failure should be shown"
    assert FAKE_HOST_PORT_DB in shown, "the error should name host, port and database"
    secrets = (FAKE_USER, FAKE_PASSWORD, FAKE_ADMIN, FAKE_ADMIN_PASSWORD)
    leaked = any(secret in shown for secret in secrets)
    assert not leaked, "the page must not show the database username or password"
    assert not page.dataframe and not page.exception


def test_plural_labels() -> None:
    assert aggregation_section.plural(1, "shape") == "1 shape"
    assert aggregation_section.plural(0, "group column") == "0 group columns"
