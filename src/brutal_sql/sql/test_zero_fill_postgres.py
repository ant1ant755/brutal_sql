"""Definition of done for ANT-85 on joins_shop: LEFT-joined counts read 0.

Uses the ANT-82 graph (joins_shop's e-commerce tables plus their derived
nodes for max_aggs=1). Bob (customer 2) has no orders in the shared seed, so
no extra rows are needed. Never skipped: start the database with
`docker compose up -d`.
"""

import pytest
from sqlalchemy import Connection

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.test_derived_join_trees_postgres import extended_shop
from brutal_sql.graph import Graph, JoinTree, JoinType, TreeEdge
from brutal_sql.sql import build_join_sql, fill_agg_slots
from brutal_sql.sql.test_derived_join_sql import customer_summary_tree, edge_between
from brutal_sql.sql.test_derived_join_sql_postgres import run_sql, tree_label
from brutal_sql.sql.test_join_builder_postgres import shop_connection  # noqa: F401
from brutal_sql.sql.test_zero_fill import nested_left_tree

pytestmark = pytest.mark.postgres

COUNT_FILL = 'COALESCE("orders_by_customer"."count_orders", 0) AS "count_orders"'
COUNT_RAW = '"orders_by_customer"."count_orders"'
TOTALS = "orders_by_customer__total_amount"


def counts_and_totals_tree(graph: Graph) -> JoinTree:
    """customer LEFT JOIN orders_by_customer LEFT JOIN its total_amount summary."""
    edges = tuple(
        TreeEdge(
            edge_between(graph, "customer", child), "customer", child, JoinType.LEFT
        )
        for child in ("orders_by_customer", TOTALS)
    )
    tables = ("customer", "orders_by_customer", TOTALS)
    return JoinTree("customer", tables, edges, graph=graph)


def count_by_customer(
    connection: Connection, settings: ConnectionSettings, sql: str
) -> dict[int, object]:
    """Run sql (customer.id first, count last) and map customer id to count."""
    rows = run_sql(connection, settings, "customer LEFT orders_by_customer", sql)
    return {row[0]: row[-1] for row in rows}


def test_left_join_keeps_every_customer_and_bob_counts_zero(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = extended_shop(joins_shop_schema)
    sql = build_join_sql(graph, customer_summary_tree(graph, JoinType.LEFT))
    assert COUNT_FILL in sql
    counts = count_by_customer(shop_connection, joins_shop_schema, sql)
    assert counts == {1: 2, 2: 0, 3: 1}


def test_without_coalesce_bob_would_count_null(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = extended_shop(joins_shop_schema)
    sql = build_join_sql(graph, customer_summary_tree(graph, JoinType.LEFT))
    raw = sql.replace(COUNT_FILL, COUNT_RAW)
    counts = count_by_customer(shop_connection, joins_shop_schema, raw)
    assert counts == {1: 2, 2: None, 3: 1}


def test_agg_slot_column_stays_null_for_bob(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = extended_shop(joins_shop_schema)
    tree = counts_and_totals_tree(graph)
    sql = fill_agg_slots(build_join_sql(graph, tree), {"agg1": "SUM"})
    assert sql.count("COALESCE") == 1
    rows = run_sql(shop_connection, joins_shop_schema, tree_label(tree), sql)
    bob = [row for row in rows if row[0] == 2]
    assert len(rows) == 3
    assert bob[0][-3:] == (0, None, None)


def test_inner_join_has_no_coalesce_and_drops_bob(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = extended_shop(joins_shop_schema)
    sql = build_join_sql(graph, customer_summary_tree(graph))
    assert "COALESCE" not in sql
    counts = count_by_customer(shop_connection, joins_shop_schema, sql)
    assert counts == {1: 2, 3: 1}


def test_nested_left_count_is_null_without_a_parent_row_and_zero_with_one(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = extended_shop(joins_shop_schema)
    tree = nested_left_tree(graph)
    rows = run_sql(
        shop_connection,
        joins_shop_schema,
        tree_label(tree),
        build_join_sql(graph, tree),
    )
    counts = {row[0]: row[-1] for row in rows if row[0] in (2, 3)}
    assert counts == {2: None, 3: 0}
