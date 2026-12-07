"""Definition of done for ANT-68: attribute variants on the annotated joins_shop.

Each variant's narrowed SQL runs on Postgres and returns exactly its columns.
Never skipped: start the database with `docker compose up -d`.
"""

import pytest
from sqlalchemy import Connection

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph, JoinTree, JoinType, TableColumn, TreeEdge
from brutal_sql.sentences import attribute_variants, skeleton_sentence
from brutal_sql.sql import build_join_sql_for_columns
from brutal_sql.sql.test_join_builder_postgres import shop_connection  # noqa: F401

pytestmark = pytest.mark.postgres

ORDERS_CUSTOMER = "orders_customer_id_fkey"
ITEMS_ORDER = "order_items_order_id_fkey"


@pytest.fixture(scope="module")
def graph(joins_shop_schema: ConnectionSettings) -> Graph:
    return annotated_shop(joins_shop_schema)


def make_tree(graph: Graph, root: str, edges: list[TreeEdge]) -> JoinTree:
    tables = (root, *(edge.child_table for edge in edges))
    return JoinTree(root, tables, tuple(edges), graph=graph)


def test_dod_variants_on_joins_shop(
    graph: Graph, shop_connection: Connection  # noqa: F811
) -> None:
    anti = TreeEdge(ORDERS_CUSTOMER, "customer", "orders", JoinType.ANTI, True)
    tree = make_tree(graph, "customer", [anti])
    variants = attribute_variants(graph, tree, skeleton_sentence(graph, tree), 2)
    assert [v.sentence for v in variants] == [
        "customer not placed orders.",
        "customer not placed orders, with name.",
        "customer not placed orders, with country.",
        "customer not placed orders, with name, with country.",
    ]
    for variant in variants:
        sql = build_join_sql_for_columns(graph, tree, variant.columns)
        result = shop_connection.exec_driver_sql(sql)
        assert list(result.keys()) == [c.column for c in variant.columns]
        assert sorted(row[0] for row in result) == [2]


def test_branch_columns_are_never_phrased_on_joins_shop(graph: Graph) -> None:
    anti = TreeEdge(ORDERS_CUSTOMER, "customer", "orders", JoinType.ANTI, True)
    items = TreeEdge(ITEMS_ORDER, "orders", "order_items")
    tree = make_tree(graph, "customer", [anti, items])
    variants = attribute_variants(graph, tree, skeleton_sentence(graph, tree), 3)
    tables = {c.table for v in variants for c in v.columns}
    assert tables == {"customer"}
    assert all("ordered at" not in v.sentence for v in variants)


def test_inner_variants_on_joins_shop_run_and_phrase_dates_with_on(
    graph: Graph, shop_connection: Connection  # noqa: F811
) -> None:
    edge = TreeEdge(ORDERS_CUSTOMER, "customer", "orders")
    tree = make_tree(graph, "customer", [edge])
    variants = attribute_variants(graph, tree, skeleton_sentence(graph, tree), 1)
    assert "customer placed orders, on ordered at." in [v.sentence for v in variants]
    assert TableColumn("orders", "customer_id") in variants[0].columns
    for variant in variants:
        sql = build_join_sql_for_columns(graph, tree, variant.columns)
        assert len(shop_connection.exec_driver_sql(sql).fetchall()) == 3
