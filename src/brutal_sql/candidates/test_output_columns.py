"""Tests for zero-filled marks in a plain candidate's output_columns (ANT-85)."""

import pytest

from brutal_sql.candidates import (
    ZERO_FILLED_SUFFIX,
    CandidateError,
    is_zero_filled,
    mark_zero_filled,
    plain_output_columns,
    unmarked_column,
)
from brutal_sql.graph import JoinType, TableColumn
from brutal_sql.graph.test_derived_tree_caps import extended_shop
from brutal_sql.sql import SqlBuildError
from brutal_sql.sql.test_derived_join_sql import customer_summary_tree

GRAPH = extended_shop()
COLUMNS = (
    TableColumn("customer", "id"),
    TableColumn("orders_by_customer", "customer_id"),
    TableColumn("orders_by_customer", "count_orders"),
)
PLAIN_NAMES = (
    "customer.id",
    "orders_by_customer.customer_id",
    "orders_by_customer.count_orders",
)


def test_marker_round_trips() -> None:
    marked = mark_zero_filled("orders_by_customer.count_orders")
    assert marked == "orders_by_customer.count_orders (zero-filled)"
    assert marked.endswith(ZERO_FILLED_SUFFIX)
    assert is_zero_filled(marked)
    assert unmarked_column(marked) == "orders_by_customer.count_orders"


def test_unmarked_name_is_not_zero_filled() -> None:
    assert not is_zero_filled("customer.id")
    assert unmarked_column("customer.id") == "customer.id"
    assert not is_zero_filled("agg1")


def test_left_joined_count_is_marked_zero_filled() -> None:
    tree = customer_summary_tree(GRAPH, JoinType.LEFT)
    names = plain_output_columns(GRAPH, tree, COLUMNS)
    assert names == (*PLAIN_NAMES[:2], "orders_by_customer.count_orders (zero-filled)")


def test_inner_joined_count_is_not_marked() -> None:
    tree = customer_summary_tree(GRAPH)
    assert plain_output_columns(GRAPH, tree, COLUMNS) == PLAIN_NAMES


def test_left_joined_agg_slot_is_not_marked() -> None:
    child = "orders_by_customer__total_amount"
    tree = customer_summary_tree(GRAPH, JoinType.LEFT, child=child)
    columns = [TableColumn(child, "customer_id"), TableColumn(child, "agg1")]
    names = plain_output_columns(GRAPH, tree, columns)
    assert names == (f"{child}.customer_id", f"{child}.agg1")


@pytest.mark.parametrize("name", ["", "  ", None, 7])
def test_bad_name_raises(name: object) -> None:
    with pytest.raises(CandidateError, match="non-blank string"):
        is_zero_filled(name)  # type: ignore[arg-type]
    with pytest.raises(CandidateError, match="non-blank string"):
        unmarked_column(name)  # type: ignore[arg-type]
    with pytest.raises(CandidateError, match="non-blank string"):
        mark_zero_filled(name)  # type: ignore[arg-type]


def test_marking_twice_raises() -> None:
    with pytest.raises(CandidateError, match="already marked"):
        mark_zero_filled(mark_zero_filled("orders_by_customer.count_orders"))


def test_bad_column_or_tree_raises() -> None:
    tree = customer_summary_tree(GRAPH, JoinType.LEFT)
    with pytest.raises(CandidateError, match="not a TableColumn"):
        plain_output_columns(GRAPH, tree, ["customer.id"])  # type: ignore[list-item]
    with pytest.raises(SqlBuildError, match="not a JoinTree"):
        plain_output_columns(GRAPH, "tree", COLUMNS)  # type: ignore[arg-type]
