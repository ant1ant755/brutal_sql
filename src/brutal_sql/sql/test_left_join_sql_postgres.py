"""Definition of done for ANT-24: LEFT JOIN SQL on joins_shop.

Never skipped: start the database with `docker compose up -d`.
"""

import pytest
from sqlalchemy import Connection

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import fetch_schema_graph, find_all_join_trees
from brutal_sql.flow.test_join_subsets_postgres import shop_without_employee
from brutal_sql.graph import (
    Graph,
    JoinTree,
    find_spanning_trees,
    generate_left_variants,
)
from brutal_sql.sql import build_join_sql
from brutal_sql.sql.test_join_builder_postgres import shop_connection  # noqa: F401

pytestmark = pytest.mark.postgres

INNER_SQL_BEFORE = (
    'SELECT "customer"."id", "customer"."name", "customer"."country", '
    '"orders"."id", "orders"."customer_id", "orders"."ordered_at", '
    '"orders"."total_amount"\n'
    'FROM "joins_shop"."customer" AS "customer"\n'
    'JOIN "joins_shop"."orders" AS "orders" '
    'ON "orders"."customer_id" = "customer"."id"'
)


def left_variant(graph: Graph, parent: str, child: str) -> JoinTree:
    """Return the single-edge LEFT variant parent -> child."""
    for tree in find_spanning_trees(graph, sorted([parent, child])):
        for variant in generate_left_variants(graph, tree):
            edge = variant.edges[0]
            if (edge.parent_table, edge.child_table) == (parent, child):
                return variant
    raise AssertionError(f"no LEFT variant {parent} -> {child}")


def test_customer_left_join_orders_keeps_the_customer_with_no_orders(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    sql = build_join_sql(graph, left_variant(graph, "customer", "orders"))
    rows = shop_connection.exec_driver_sql(sql).fetchall()
    # Columns: customer id, name, country, then orders id, customer_id, ...
    without_orders = [row for row in rows if row[3] is None]
    assert [row[1] for row in without_orders] == ["Bob"]
    assert all(value is None for value in without_orders[0][3:])


def test_complaints_left_join_orders_keeps_the_complaint_with_no_order(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    sql = build_join_sql(graph, left_variant(graph, "complaints", "orders"))
    rows = shop_connection.exec_driver_sql(sql).fetchall()
    assert sorted(row[0] for row in rows) == [1000, 1001]
    # Columns: complaints id, customer_id, order_id, created_at, then orders.
    no_order = [row for row in rows if row[0] == 1001]
    assert no_order[0][2] is None
    assert all(value is None for value in no_order[0][4:])


def test_every_left_variant_runs(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    # The full graph, so the LEFT join onto the managers mirror runs too.
    graph = fetch_schema_graph(joins_shop_schema)
    variants = [
        variant
        for tree in find_all_join_trees(graph, 5)
        for variant in generate_left_variants(graph, tree)
    ]
    assert variants
    for variant in variants:
        shop_connection.exec_driver_sql(build_join_sql(graph, variant)).fetchall()


def test_inner_tree_text_is_unchanged(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    tree = find_spanning_trees(graph, ["customer", "orders"])[0]
    assert build_join_sql(graph, tree) == INNER_SQL_BEFORE


def test_employee_left_join_managers_keeps_the_top_level_employee(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    sql = build_join_sql(graph, left_variant(graph, "employee", "managers"))
    assert 'LEFT JOIN (SELECT DISTINCT m."' in sql
    rows = shop_connection.exec_driver_sql(sql).mappings().fetchall()
    assert len(rows) == 3
    keys = list(rows[0].keys())
    employee_name = keys.index("name")
    manager_name = len(keys) - 1 - keys[::-1].index("name")
    pairs = {
        (list(row.values())[employee_name], list(row.values())[manager_name])
        for row in rows
    }
    assert pairs == {("Ada", None), ("Grace", "Ada"), ("Linus", "Grace")}
