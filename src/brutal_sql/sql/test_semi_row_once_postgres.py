"""Definition of done for ANT-36: a SEMI join returns each root row once.

Tests only: SEMI (EXISTS) must not repeat a parent that matches several
children, where the equivalent inner join does. Never skipped: start the
database with `docker compose up -d`.
"""

from collections import Counter

import pytest
from sqlalchemy import Connection

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.test_join_subsets_postgres import shop_without_employee
from brutal_sql.graph import (
    Graph,
    JoinTree,
    JoinType,
    find_spanning_trees,
    generate_semi_variants,
)
from brutal_sql.sql import build_join_sql
from brutal_sql.sql.test_join_builder_postgres import shop_connection  # noqa: F401

pytestmark = pytest.mark.postgres


def semi_variant(graph: Graph, tables: list[str]) -> JoinTree:
    """Return the customer SEMI orders variant over tables (orders as SEMI child)."""
    tree = find_spanning_trees(graph, tables)[0]
    for variant in generate_semi_variants(graph, tree, semi_branches=True):
        semi = [e for e in variant.edges if e.join_type is JoinType.SEMI]
        if variant.root == "customer" and semi[0].child_table == "orders":
            return variant
    raise AssertionError(f"no customer SEMI orders variant over {tables}")


def inner_tree(graph: Graph, tables: list[str]) -> JoinTree:
    """Return the all-INNER tree over tables, rooted at customer."""
    tree = find_spanning_trees(graph, tables)[0]
    assert all(e.join_type is JoinType.INNER for e in tree.edges)
    return tree


def customer_names(connection: Connection, sql: str) -> Counter[str]:
    """Run sql and count how often each customer name comes back."""
    rows = connection.exec_driver_sql(sql).mappings().fetchall()
    return Counter(row["name"] for row in rows)


def test_semi_returns_each_customer_with_orders_once(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    sql = build_join_sql(graph, semi_variant(graph, ["customer", "orders"]))
    names = customer_names(shop_connection, sql)
    distinct = shop_connection.exec_driver_sql(
        'SELECT COUNT(DISTINCT customer_id) FROM "joins_shop"."orders"'
    ).scalar_one()
    assert sum(names.values()) == distinct == 2
    assert names == Counter({"Alice": 1, "Carol": 1})


def test_inner_join_repeats_a_customer_that_semi_returns_once(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    tables = ["customer", "orders"]
    inner = customer_names(
        shop_connection, build_join_sql(graph, inner_tree(graph, tables))
    )
    semi = customer_names(
        shop_connection, build_join_sql(graph, semi_variant(graph, tables))
    )
    assert sum(inner.values()) > sum(semi.values())
    assert inner["Alice"] == 2 and semi["Alice"] == 1
    assert set(inner) == set(semi)


def test_branch_semi_returns_each_customer_once(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    tables = ["customer", "orders", "order_items"]
    inner = customer_names(
        shop_connection, build_join_sql(graph, inner_tree(graph, tables))
    )
    semi = customer_names(
        shop_connection, build_join_sql(graph, semi_variant(graph, tables))
    )
    # Alice's 2 orders hold 3 items: 3 inner rows, 1 SEMI row.
    assert inner["Alice"] == 3
    assert semi == Counter({"Alice": 1})
