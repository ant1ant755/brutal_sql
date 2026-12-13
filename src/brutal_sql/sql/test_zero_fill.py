"""Unit tests for zero-filled counts of LEFT-joined derived nodes (ANT-85)."""

import pytest

from brutal_sql.graph import (
    Graph,
    GraphError,
    JoinTree,
    JoinType,
    TableColumn,
    TreeEdge,
)
from brutal_sql.graph.test_derived_tree_caps import base_shop, extended_shop
from brutal_sql.sql import (
    SqlBuildError,
    build_join_sql,
    build_join_sql_for_columns,
    select_expression,
    zero_fill_guards,
    zero_filled_columns,
)
from brutal_sql.sql.test_derived_join_sql import customer_summary_tree, edge_between

COUNT = TableColumn("orders_by_customer", "count_orders")
FILLED = 'COALESCE("orders_by_customer"."count_orders", 0) AS "count_orders"'
INNER_SELECT = (
    'SELECT "customer"."id", "orders_by_customer"."customer_id", '
    '"orders_by_customer"."count_orders"'
)
GRAPH = extended_shop()


def left_branch_tree() -> JoinTree:
    """customer LEFT JOIN (orders JOIN order_items_by_order): INNER under LEFT."""
    left = TreeEdge(
        edge_between(GRAPH, "customer", "orders"),
        "customer",
        "orders",
        JoinType.LEFT,
        wrapped=True,
    )
    inner = TreeEdge(
        edge_between(GRAPH, "orders", "order_items_by_order"),
        "orders",
        "order_items_by_order",
    )
    tables = ("customer", "orders", "order_items_by_order")
    return JoinTree("customer", tables, (left, inner), graph=GRAPH)


def test_left_join_zero_fills_the_count_column() -> None:
    tree = customer_summary_tree(GRAPH, JoinType.LEFT)
    assert zero_filled_columns(GRAPH, tree) == {COUNT}
    select = build_join_sql(GRAPH, tree).split("\n")[0]
    assert select == (
        f'SELECT "customer"."id", "orders_by_customer"."customer_id", {FILLED}'
    )


def test_left_join_zero_fills_the_count_in_a_chosen_column_list() -> None:
    tree = customer_summary_tree(GRAPH, JoinType.LEFT)
    columns = [COUNT, TableColumn("customer", "id")]
    sql = build_join_sql_for_columns(GRAPH, tree, columns)
    assert sql.split("\n")[0] == f'SELECT {FILLED}, "customer"."id"'


def test_left_join_leaves_an_agg_slot_column_null() -> None:
    tree = customer_summary_tree(
        GRAPH, JoinType.LEFT, child="orders_by_customer__total_amount"
    )
    assert zero_filled_columns(GRAPH, tree) == frozenset()
    assert "COALESCE" not in build_join_sql(GRAPH, tree)


def test_inner_join_is_unchanged() -> None:
    tree = customer_summary_tree(GRAPH)
    assert zero_filled_columns(GRAPH, tree) == frozenset()
    sql = build_join_sql(GRAPH, tree)
    assert "COALESCE" not in sql
    assert sql.split("\n")[0] == INNER_SELECT


@pytest.mark.parametrize("join_type", [JoinType.ANTI, JoinType.SEMI])
def test_filter_edges_have_no_zero_filled_column(join_type: JoinType) -> None:
    tree = customer_summary_tree(GRAPH, join_type)
    assert zero_filled_columns(GRAPH, tree) == frozenset()
    assert "COALESCE" not in build_join_sql(GRAPH, tree)


def test_summary_as_root_is_not_zero_filled() -> None:
    summary, customer = "orders_by_customer", "customer"
    edge = TreeEdge(
        edge_between(GRAPH, summary, customer), summary, customer, JoinType.LEFT
    )
    tree = JoinTree(summary, (summary, customer), (edge,), graph=GRAPH)
    assert zero_filled_columns(GRAPH, tree) == frozenset()


def test_inner_summary_under_a_left_branch_is_not_zero_filled() -> None:
    tree = left_branch_tree()
    assert zero_filled_columns(GRAPH, tree) == frozenset()
    assert "COALESCE" not in build_join_sql(GRAPH, tree)


def test_select_expression_writes_plain_or_zero_filled_columns() -> None:
    plain = TableColumn("customer", "id")
    assert select_expression(plain, {COUNT}) == '"customer"."id"'
    assert select_expression(COUNT, {COUNT}) == FILLED
    assert (
        select_expression(COUNT, frozenset()) == '"orders_by_customer"."count_orders"'
    )


def test_bad_input_raises() -> None:
    tree = customer_summary_tree(GRAPH, JoinType.LEFT)
    with pytest.raises(SqlBuildError, match="not a Graph"):
        zero_filled_columns("shop", tree)  # type: ignore[arg-type]
    with pytest.raises(SqlBuildError, match="not a JoinTree"):
        zero_filled_columns(GRAPH, "tree")  # type: ignore[arg-type]
    with pytest.raises(SqlBuildError, match="not a TableColumn"):
        select_expression("customer.id", {COUNT})  # type: ignore[arg-type]


def test_tree_of_another_graph_raises() -> None:
    tree = customer_summary_tree(GRAPH, JoinType.LEFT)
    with pytest.raises(GraphError):
        zero_filled_columns(base_shop(), tree)


def nested_left_tree(graph: Graph = GRAPH) -> JoinTree:
    """customer LEFT JOIN orders LEFT JOIN order_items_by_order."""
    path = (("customer", "orders"), ("orders", "order_items_by_order"))
    edges = tuple(
        TreeEdge(edge_between(graph, parent, child), parent, child, JoinType.LEFT)
        for parent, child in path
    )
    tables = ("customer", "orders", "order_items_by_order")
    return JoinTree("customer", tables, edges, graph=graph)


ITEMS = TableColumn("order_items_by_order", "count_order_items")
GUARDED = (
    'CASE WHEN "orders"."id" IS NOT NULL THEN '
    'COALESCE("order_items_by_order"."count_order_items", 0) END '
    'AS "count_order_items"'
)


def test_left_under_left_guards_the_zero_with_the_parent_key() -> None:
    tree = nested_left_tree()
    assert zero_fill_guards(GRAPH, tree) == {ITEMS: (TableColumn("orders", "id"),)}
    assert zero_filled_columns(GRAPH, tree) == {ITEMS}
    assert build_join_sql(GRAPH, tree).split("\n")[0].endswith(f", {GUARDED}")


def test_left_from_the_root_has_no_guard() -> None:
    tree = customer_summary_tree(GRAPH, JoinType.LEFT)
    assert zero_fill_guards(GRAPH, tree) == {COUNT: ()}


def test_select_expression_writes_a_guarded_zero() -> None:
    guards = {ITEMS: (TableColumn("orders", "id"),)}
    assert select_expression(ITEMS, guards) == GUARDED
    assert select_expression(COUNT, guards) == '"orders_by_customer"."count_orders"'


def test_guards_of_bad_input_raise() -> None:
    with pytest.raises(SqlBuildError, match="not a Graph"):
        zero_fill_guards(None, nested_left_tree())  # type: ignore[arg-type]
    with pytest.raises(SqlBuildError, match="not a JoinTree"):
        zero_fill_guards(GRAPH, None)  # type: ignore[arg-type]
