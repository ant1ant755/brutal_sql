"""Definition of done for ANT-32: the SELECT lists only output tables.

Never skipped: start the database with `docker compose up -d`.
"""

import pytest
from sqlalchemy import Connection

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import fetch_schema_graph, find_all_join_trees
from brutal_sql.flow.test_join_subsets_postgres import shop_without_employee
from brutal_sql.graph import (
    JoinType,
    find_spanning_trees,
    generate_anti_variants,
    output_tables,
)
from brutal_sql.sql import build_join_sql
from brutal_sql.sql.test_join_builder_postgres import shop_connection  # noqa: F401

pytestmark = pytest.mark.postgres


def test_customers_with_no_orders_selects_only_customer_columns(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    tree = find_spanning_trees(graph, ["customer", "orders"])[0]
    variant = next(
        v for v in generate_anti_variants(graph, tree) if v.root == "customer"
    )
    sql = build_join_sql(graph, variant)
    result = shop_connection.exec_driver_sql(sql)
    customer_columns = {a.name for a in graph.get_node("customer").attributes}
    assert set(result.keys()) <= customer_columns
    assert '"orders".' not in sql.split("\n")[0]


def test_never_ordered_a_product_selects_no_branch_column(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    tables = ["customer", "orders", "order_items", "products"]
    tree = find_spanning_trees(graph, tables)[0]
    variant = next(
        v
        for v in generate_anti_variants(graph, tree, anti_branches=True)
        if v.root == "customer"
        and any(
            e.join_type is JoinType.ANTI and e.child_table == "orders" for e in v.edges
        )
    )
    sql = build_join_sql(graph, variant)
    select = sql.split("\n")[0]
    for table in ("orders", "order_items", "products"):
        assert f'"{table}".' not in select
    assert output_tables(variant) == ["customer"]
    shop_connection.exec_driver_sql(sql).fetchall()


def test_select_lists_exactly_the_output_tables(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    for tree in find_all_join_trees(graph, 4):
        for variant in generate_anti_variants(graph, tree, anti_branches=True):
            select = build_join_sql(graph, variant).split("\n")[0]
            outputs = set(output_tables(variant))
            for table in variant.tables:
                assert (f'"{table}".' in select) == (table in outputs), table
