"""Unit tests for derived nodes written as subqueries in join SQL (no database)."""

import pytest

from brutal_sql.graph import (
    Graph,
    JoinTree,
    JoinTreeError,
    JoinType,
    TreeEdge,
)
from brutal_sql.graph.test_derived_tree_caps import base_shop, extended_shop
from brutal_sql.sql import SqlBuildError, build_join_sql, fill_agg_slots

SUMMARY = (
    '(SELECT "orders"."customer_id", COUNT(DISTINCT "orders"."id") AS '
    '"count_orders" FROM "shop"."orders" AS "orders" WHERE "orders"."customer_id" '
    'IS NOT NULL GROUP BY "orders"."customer_id") AS "orders_by_customer"'
)
ON = 'ON "orders_by_customer"."customer_id" = "customer"."id"'
WHERE = 'WHERE "orders_by_customer"."customer_id" = "customer"."id"'
BACK_ON = 'ON "customer"."id" = "orders_by_customer"."customer_id"'


def edge_between(graph: Graph, parent: str, child: str) -> str:
    """Return the edge_id of parent's edge to child."""
    return next(
        edge.edge_id
        for edge in graph.get_node(parent).edges
        if edge.target_table == child
    )


def customer_summary_tree(
    graph: Graph,
    join_type: JoinType = JoinType.INNER,
    child: str = "orders_by_customer",
) -> JoinTree:
    """customer -> child with one edge of join_type (wrapped for ANTI/SEMI)."""
    wrapped = join_type in (JoinType.ANTI, JoinType.SEMI)
    edge = TreeEdge(
        edge_between(graph, "customer", child), "customer", child, join_type, wrapped
    )
    return JoinTree("customer", ("customer", child), (edge,), graph=graph)


def test_inner_join_writes_the_summary_as_a_subquery() -> None:
    graph = extended_shop()
    lines = build_join_sql(graph, customer_summary_tree(graph)).split("\n")
    assert lines[0] == (
        'SELECT "customer"."id", "orders_by_customer"."customer_id", '
        '"orders_by_customer"."count_orders"'
    )
    assert lines[1:] == ['FROM "shop"."customer" AS "customer"', f"JOIN {SUMMARY} {ON}"]


def test_left_join_writes_the_summary_as_a_subquery() -> None:
    graph = extended_shop()
    sql = build_join_sql(graph, customer_summary_tree(graph, JoinType.LEFT))
    assert sql.split("\n")[2] == f"LEFT JOIN {SUMMARY} {ON}"


@pytest.mark.parametrize(
    ("join_type", "keyword"), [(JoinType.ANTI, "NOT EXISTS"), (JoinType.SEMI, "EXISTS")]
)
def test_filter_edges_put_the_summary_inside_the_subquery(
    join_type: JoinType, keyword: str
) -> None:
    graph = extended_shop()
    lines = build_join_sql(graph, customer_summary_tree(graph, join_type)).split("\n")
    assert lines[0] == 'SELECT "customer"."id"'
    assert lines[2] == f"WHERE {keyword} (SELECT 1 FROM {SUMMARY} {WHERE})"


def test_summary_as_root_goes_in_from() -> None:
    graph = extended_shop()
    summary, customer = "orders_by_customer", "customer"
    edge = TreeEdge(edge_between(graph, summary, customer), summary, customer)
    tree = JoinTree(summary, (summary, customer), (edge,), graph=graph)
    lines = build_join_sql(graph, tree).split("\n")
    assert lines[1] == f"FROM {SUMMARY}"
    assert lines[2] == f'JOIN "shop"."customer" AS "customer" {BACK_ON}'


def test_agg_slot_in_the_subquery_is_kept_then_filled() -> None:
    graph = extended_shop()
    tree = customer_summary_tree(graph, child="orders_by_customer__total_amount")
    sql = build_join_sql(graph, tree)
    assert '{agg1}("orders"."total_amount") AS "agg1"' in sql
    assert '"orders_by_customer__total_amount"."agg1"' in sql.split("\n")[0]
    filled = fill_agg_slots(sql, {"agg1": "SUM"})
    assert 'SUM("orders"."total_amount") AS "agg1"' in filled


def test_wrapped_left_edge_to_a_summary_is_rejected() -> None:
    graph = extended_shop()
    edge = TreeEdge(
        edge_between(graph, "customer", "orders_by_customer"),
        "customer",
        "orders_by_customer",
        JoinType.LEFT,
        wrapped=True,
    )
    tree = JoinTree(
        "customer", ("customer", "orders_by_customer"), (edge,), graph=graph
    )
    with pytest.raises(SqlBuildError, match="no branch to bracket"):
        build_join_sql(graph, tree)


def test_summary_tree_on_a_graph_without_the_summary_is_rejected() -> None:
    tree = customer_summary_tree(extended_shop())
    with pytest.raises(JoinTreeError):
        build_join_sql(base_shop(), tree)
