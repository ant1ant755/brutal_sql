"""Definition of done for ANT-38: combined join types on joins_shop.

Never skipped: start the database with `docker compose up -d`.
"""

import pytest
from sqlalchemy import Connection

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import fetch_schema_graph, find_all_join_trees
from brutal_sql.flow.test_join_subsets_postgres import shop_without_employee
from brutal_sql.graph import (
    JoinTree,
    JoinType,
    find_spanning_trees,
    generate_join_variants,
)
from brutal_sql.graph.test_join_combinations import brute_force_variants, edges_above
from brutal_sql.sql import build_join_sql
from brutal_sql.sql.test_join_builder_postgres import shop_connection  # noqa: F401

pytestmark = pytest.mark.postgres

FILTERS = (JoinType.ANTI, JoinType.SEMI)


def shape(tree: JoinTree) -> set[tuple[str, str, JoinType]]:
    """Return the tree's edges as (parent, child, join type)."""
    return {
        (edge.parent_table, edge.child_table, edge.join_type) for edge in tree.edges
    }


def test_orders_with_their_customer_that_got_no_complaint(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    tree = find_spanning_trees(graph, ["complaints", "customer", "orders"])
    wanted = {
        ("orders", "customer", JoinType.INNER),
        ("orders", "complaints", JoinType.ANTI),
    }
    variant = next(
        v
        for t in tree
        for v in generate_join_variants(graph, t)
        if v.root == "orders" and shape(v) == wanted
    )
    sql = build_join_sql(graph, variant)
    rows = shop_connection.exec_driver_sql(sql).mappings().fetchall()
    # Complaint 1000 is about order 10; orders 11 (Alice) and 12 (Carol) have none.
    assert sorted(row["name"] for row in rows) == ["Alice", "Carol"]
    assert "WHERE NOT EXISTS (SELECT 1 FROM" in sql
    assert '"complaints".' not in sql.split("\n")[0]


def all_variants(settings: ConnectionSettings, max_tables: int) -> list[JoinTree]:
    graph = fetch_schema_graph(settings)
    return [
        variant
        for tree in find_all_join_trees(graph, max_tables)
        for variant in generate_join_variants(graph, tree)
    ]


def test_every_variant_is_valid_and_follows_the_rules(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    variants = all_variants(joins_shop_schema, 4)
    assert variants
    for variant in variants:
        JoinTree(variant.root, variant.tables, variant.edges, graph=graph)
        for edge in variant.edges:
            above = [e.join_type for e in edges_above(variant, edge)]
            if any(join_type in FILTERS for join_type in above):
                assert edge.join_type is JoinType.INNER
            if edge.join_type in FILTERS:
                assert JoinType.LEFT not in above


def test_every_variant_up_to_three_tables_runs(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    variants = all_variants(joins_shop_schema, 3)
    assert variants
    for variant in variants:
        shop_connection.exec_driver_sql(build_join_sql(graph, variant)).fetchall()


def test_generator_matches_the_rules_on_joins_shop(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    trees = find_all_join_trees(graph, 4)
    assert trees
    for tree in trees:
        generated = generate_join_variants(graph, tree)
        assert set(generated) == brute_force_variants(graph, tree)
