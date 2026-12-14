"""Unit tests for pattern 6, an aggregate of an aggregate (ANT-86, no database).

"Average number of orders per customer, by country" is an aggregation shape
over customer + orders_by_customer: GROUP BY customer.country with an AGG
slot on the derived count_orders. On a LEFT edge the slot aggregates the
zero-filled count, so a customer with no orders counts as 0.
"""

import pytest

from brutal_sql.graph import (
    AggregationShape,
    AggSlot,
    ColumnRole,
    CountItem,
    Graph,
    JoinTree,
    JoinType,
    TableColumn,
    generate_derived_nodes,
)
from brutal_sql.graph.test_derived_tree_caps import column, link, table
from brutal_sql.sql import (
    SqlBuildError,
    build_aggregation_sql,
    fill_agg_slots,
    zero_filled_expression,
)
from brutal_sql.sql.test_derived_join_sql import customer_summary_tree
from brutal_sql.sql.test_zero_fill import nested_left_tree

COUNTRY = TableColumn("customer", "country")
COUNT = TableColumn("orders_by_customer", "count_orders")
ITEMS = TableColumn("order_items_by_order", "count_order_items")
RAW_SLOT = '{agg1}("orders_by_customer"."count_orders") AS "agg1"'
FILLED_SLOT = '{agg1}(COALESCE("orders_by_customer"."count_orders", 0)) AS "agg1"'
GUARDED_SLOT = (
    '{agg1}(CASE WHEN "orders"."id" IS NOT NULL THEN '
    'COALESCE("order_items_by_order"."count_order_items", 0) END) AS "agg1"'
)


def country_shop() -> Graph:
    """customer(country) <- orders(total_amount) <- order_items, with summaries."""
    graph = Graph(
        "shop",
        [
            table("customer", column("country", ColumnRole.CATEGORY)),
            table(
                "orders",
                column("customer_id"),
                column("total_amount", ColumnRole.MEASURE),
            ),
            table("order_items", column("order_id")),
        ],
    )
    link(graph, "orders", "customer_id", "customer")
    link(graph, "order_items", "order_id", "orders")
    return generate_derived_nodes(graph, 1)


GRAPH = country_shop()


def country_shape(
    tree: JoinTree, measure: TableColumn = COUNT, graph: Graph = GRAPH
) -> AggregationShape:
    """GROUP BY customer.country with agg1 on measure."""
    slot = AggSlot("agg1", measure.table, measure.column)
    return AggregationShape(tree, (COUNTRY,), (slot,), (), graph=graph)


def test_inner_tree_aggregates_the_raw_count() -> None:
    tree = customer_summary_tree(GRAPH)
    lines = build_aggregation_sql(GRAPH, country_shape(tree)).split("\n")
    assert lines[0] == f'SELECT "customer"."country", {RAW_SLOT}'
    assert lines[-1] == 'GROUP BY "customer"."country"'
    assert "COALESCE" not in "\n".join(lines)


def test_left_tree_aggregates_the_zero_filled_count() -> None:
    tree = customer_summary_tree(GRAPH, JoinType.LEFT)
    sql = build_aggregation_sql(GRAPH, country_shape(tree))
    assert sql.split("\n")[0] == f'SELECT "customer"."country", {FILLED_SLOT}'
    assert sql.split("\n")[2].startswith("LEFT JOIN (SELECT")


def test_filled_with_avg_the_left_slot_reads_avg_of_coalesce() -> None:
    tree = customer_summary_tree(GRAPH, JoinType.LEFT)
    sql = fill_agg_slots(
        build_aggregation_sql(GRAPH, country_shape(tree)), {"agg1": "AVG"}
    )
    assert 'AVG(COALESCE("orders_by_customer"."count_orders", 0)) AS "agg1"' in sql


def test_left_under_left_guards_the_zero_with_the_parent_key() -> None:
    tree = nested_left_tree(GRAPH)
    sql = build_aggregation_sql(GRAPH, country_shape(tree, ITEMS))
    assert sql.split("\n")[0] == f'SELECT "customer"."country", {GUARDED_SLOT}'


def test_count_items_and_plain_tables_are_not_zero_filled() -> None:
    tree = customer_summary_tree(GRAPH, JoinType.LEFT)
    count = CountItem("orders_by_customer", "customer_id")
    shape = AggregationShape(tree, (COUNTRY,), (), (count,), graph=GRAPH)
    sql = build_aggregation_sql(GRAPH, shape)
    assert "COALESCE" not in sql
    assert 'COUNT(DISTINCT "orders_by_customer"."customer_id")' in sql


def test_derived_node_with_agg_slots_gets_the_next_slot_name() -> None:
    tree = customer_summary_tree(
        GRAPH, JoinType.LEFT, child="orders_by_customer__total_amount"
    )
    measure = TableColumn("orders_by_customer__total_amount", "agg1")
    sql = build_aggregation_sql(GRAPH, country_shape(tree, measure))
    assert '{agg1}("orders_by_customer__total_amount"."agg1") AS "agg1"' in sql
    assert '{agg2}("orders"."total_amount") AS "agg1"' in sql
    filled = fill_agg_slots(sql, {"agg1": "AVG", "agg2": "SUM"})
    assert 'AVG("orders_by_customer__total_amount"."agg1")' in filled
    assert 'SUM("orders"."total_amount")' in filled


def test_not_a_shape_raises() -> None:
    with pytest.raises(SqlBuildError, match="not an AggregationShape"):
        build_aggregation_sql(GRAPH, customer_summary_tree(GRAPH))  # type: ignore


def test_zero_filled_expression_has_no_alias() -> None:
    guards = {ITEMS: (TableColumn("orders", "id"),)}
    assert zero_filled_expression(COUNT, {COUNT}) == (
        'COALESCE("orders_by_customer"."count_orders", 0)'
    )
    assert zero_filled_expression(ITEMS, guards) == (
        'CASE WHEN "orders"."id" IS NOT NULL THEN '
        'COALESCE("order_items_by_order"."count_order_items", 0) END'
    )
    assert zero_filled_expression(COUNTRY, {COUNT}) == '"customer"."country"'


def test_zero_filled_expression_of_a_bad_column_raises() -> None:
    with pytest.raises(SqlBuildError, match="not a TableColumn"):
        zero_filled_expression("customer.country", {COUNT})  # type: ignore
