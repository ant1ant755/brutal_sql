"""Definition of done for ANT-63: the "Aggregation shapes" page on joins_shop.

Runs the real page with AppTest against the Docker Postgres. Never skipped:
start the database with `docker compose up -d`.
"""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import find_all_join_variants, generate_aggregation_shapes
from brutal_sql.flow.join_tree_view import load_join_graph
from brutal_sql.flow.test_golden_count_postgres import ANNOTATIONS_FILE
from brutal_sql.graph import Graph, JoinTree
from brutal_sql.ui import aggregation_shapes_page

pytestmark = pytest.mark.postgres

PAGE_PATH = Path(__file__).parents[1] / "pages" / "2_Aggregation_shapes.py"
RUN_TIMEOUT = 60


def shop_graph(settings: ConnectionSettings) -> Graph:
    """joins_shop as the page loads it: annotated, employee left out."""
    return load_join_graph(settings, ANNOTATIONS_FILE, ["employee"])


def customer_orders_index(graph: Graph) -> tuple[int, JoinTree]:
    """The position and tree of customer JOIN orders, rooted at customer."""
    for index, tree in enumerate(find_all_join_variants(graph, 2)):
        if set(tree.tables) == {"customer", "orders"} and tree.root == "customer":
            if all(edge.join_type.value == "inner" for edge in tree.edges):
                return index, tree
    raise AssertionError("no customer JOIN orders tree")


def shown(tree_index: int = 0) -> AppTest:
    """The page after showing joins_shop at caps 2/1/1 and choosing a tree."""
    page = AppTest.from_file(str(PAGE_PATH)).run(timeout=RUN_TIMEOUT)
    page.text_input(key="agg_schema").input("joins_shop")
    page.number_input(key="agg_max_tables").set_value(2)
    page.text_input(key="agg_annotations").input(str(ANNOTATIONS_FILE))
    page.text_input(key="agg_left_out").input("employee")
    page.button(key="agg_show").click()
    page = page.run(timeout=RUN_TIMEOUT)
    page.selectbox(key="agg_tree").set_value(tree_index)
    return page.run(timeout=RUN_TIMEOUT)


def test_a_chosen_tree_lists_its_generated_shapes(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = shop_graph(joins_shop_schema)
    index, tree = customer_orders_index(graph)
    page = shown(index)
    assert not page.error and not page.exception
    expected = len(generate_aggregation_shapes(graph, tree, 1, 1))
    assert expected > 0
    assert page.metric[1].value == str(expected)
    assert len(page.code) == expected
    assert page.table, "the count report should be shown"


def test_running_a_shape_with_sum_shows_rows(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = shop_graph(joins_shop_schema)
    index, tree = customer_orders_index(graph)
    shapes = generate_aggregation_shapes(graph, tree, 1, 1)
    with_slot = next(i for i, n in enumerate(shapes) if n.shape.agg_slots)
    page = shown(index)
    page.selectbox(key="agg_run_shape").set_value(with_slot)
    page.selectbox(key="agg_function").set_value("SUM")
    page.button(key="agg_run").click()
    page = page.run(timeout=RUN_TIMEOUT)
    assert not page.error and not page.exception
    assert len(page.dataframe) == 1 and len(page.dataframe[0].value) > 0


def test_an_estimate_over_the_limit_shows_the_error(
    joins_shop_schema: ConnectionSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(aggregation_shapes_page, "CANDIDATE_LIMIT", 5)
    page = AppTest.from_file(str(PAGE_PATH)).run(timeout=RUN_TIMEOUT)
    page.text_input(key="agg_schema").input("joins_shop")
    page.text_input(key="agg_annotations").input(str(ANNOTATIONS_FILE))
    page.text_input(key="agg_left_out").input("employee")
    page.button(key="agg_show").click()
    page = page.run(timeout=RUN_TIMEOUT)
    assert not page.exception
    assert "over max_candidates 5" in page.error[0].value
    assert not page.code and not page.table
