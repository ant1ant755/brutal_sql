"""Definition of done for ANT-63: aggregation shapes on the Join trees page.

Runs the real page with AppTest against the Docker Postgres. Never skipped:
start the database with `docker compose up -d`.
"""

import pytest
from streamlit.testing.v1 import AppTest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import find_all_join_variants, generate_aggregation_shapes
from brutal_sql.flow.join_tree_view import load_join_graph
from brutal_sql.flow.test_golden_count_postgres import ANNOTATIONS_FILE
from brutal_sql.graph import Graph, JoinTree, JoinType
from brutal_sql.ui import aggregation_section
from brutal_sql.ui.test_join_trees_page import RUN_TIMEOUT, open_page

pytestmark = pytest.mark.postgres


def shop_graph(settings: ConnectionSettings) -> Graph:
    """joins_shop as the page loads it: annotated, employee left out."""
    return load_join_graph(settings, ANNOTATIONS_FILE, ["employee"])


def customer_orders(graph: Graph) -> tuple[int, JoinTree]:
    """The position and tree of customer JOIN orders, rooted at customer."""
    for index, tree in enumerate(find_all_join_variants(graph, 2)):
        inner = all(edge.join_type is JoinType.INNER for edge in tree.edges)
        if set(tree.tables) == {"customer", "orders"} and tree.root == "customer":
            if inner:
                return index, tree
    raise AssertionError("no customer JOIN orders tree")


def shown(tree_index: int | None) -> AppTest:
    """The page showing joins_shop at max_tables 2, caps 1/1, a tree chosen."""
    page = open_page()
    page.text_input(key="schema").input("joins_shop")
    page.number_input(key="max_tables").set_value(2)
    page.text_input(key="annotations").input(str(ANNOTATIONS_FILE))
    page.text_input(key="left_out").input("employee")
    page.button(key="show").click()
    page = page.run(timeout=RUN_TIMEOUT)
    if tree_index is not None:
        page.selectbox(key="agg_tree").set_value(tree_index)
        page = page.run(timeout=RUN_TIMEOUT)
    return page


def test_a_chosen_tree_lists_its_generated_shapes(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = shop_graph(joins_shop_schema)
    index, tree = customer_orders(graph)
    join_code = len(shown(None).code)
    page = shown(index)
    assert not page.error and not page.exception
    expected = len(generate_aggregation_shapes(graph, tree, 1, 1))
    assert expected > 0 and page.metric[2].value == str(expected)
    assert len(page.code) == join_code + expected


def test_running_a_shape_with_sum_shows_rows(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = shop_graph(joins_shop_schema)
    index, tree = customer_orders(graph)
    shapes = generate_aggregation_shapes(graph, tree, 1, 1)
    with_slot = next(i for i, named in enumerate(shapes) if named.shape.agg_slots)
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
    monkeypatch.setattr(aggregation_section, "CANDIDATE_LIMIT", 5)
    page = shown(None)
    assert not page.exception
    assert "over max_candidates 5" in page.error[0].value
    assert page.metric[0].value, "the join trees are still shown"
