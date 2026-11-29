"""Definition of done for ANT-34: single-edge SEMI joins on joins_shop.

Never skipped: start the database with `docker compose up -d`.
"""

import pytest
from sqlalchemy import Connection

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import fetch_schema_graph, find_all_join_trees
from brutal_sql.flow.test_join_subsets_postgres import shop_without_employee
from brutal_sql.graph import find_spanning_trees, generate_semi_variants
from brutal_sql.graph.test_semi_variants import semi_edges
from brutal_sql.sql import build_join_sql
from brutal_sql.sql.test_anti_join_sql_postgres import EXPECTED_DIRECTIONS
from brutal_sql.sql.test_join_builder_postgres import shop_connection  # noqa: F401

pytestmark = pytest.mark.postgres


def test_two_table_trees_give_exactly_six_semi_variants(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    trees = [t for t in find_all_join_trees(graph, 2) if len(t.tables) == 2]
    variants = [v for tree in trees for v in generate_semi_variants(graph, tree)]
    assert len(variants) == 6
    assert {semi_edges(v)[0] for v in variants} == EXPECTED_DIRECTIONS
    assert all(v.edges[0].wrapped for v in variants)


def test_customers_who_placed_an_order(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    tree = find_spanning_trees(graph, ["customer", "orders"])[0]
    variant = next(
        v
        for v in generate_semi_variants(graph, tree)
        if semi_edges(v) == [("customer", "orders")]
    )
    sql = build_join_sql(graph, variant)
    rows = shop_connection.exec_driver_sql(sql).mappings().fetchall()
    # Alice has two orders but appears once; Carol has one; Bob has none.
    assert sorted(row["name"] for row in rows) == ["Alice", "Carol"]
    assert set(rows[0].keys()) == {"id", "name", "country"}


def test_every_semi_variant_runs(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    count = 0
    for tree in find_all_join_trees(graph, 5):
        for variant in generate_semi_variants(graph, tree):
            sql = build_join_sql(graph, variant)
            assert "WHERE EXISTS (SELECT 1 FROM" in sql
            shop_connection.exec_driver_sql(sql).fetchall()
            count += 1
    assert count > 0
