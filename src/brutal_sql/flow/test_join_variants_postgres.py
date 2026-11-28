"""Definition of done for ANT-23: LEFT variants of the 2-table trees of joins_shop.

Never skipped: start the database with `docker compose up -d`.
"""

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import find_all_join_trees
from brutal_sql.flow.test_join_subsets_postgres import shop_without_employee
from brutal_sql.graph import (
    JoinType,
    generate_left_variants,
    is_tree_edge_outer_eligible,
)

pytestmark = pytest.mark.postgres

EXPECTED_LEFT_EDGES = {
    ("customer", "orders"),
    ("customer", "complaints"),
    ("orders", "order_items"),
    ("orders", "complaints"),
    ("complaints", "orders"),
    ("products", "order_items"),
}


def test_two_table_trees_give_exactly_six_left_variants(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    trees = [t for t in find_all_join_trees(graph, 2) if len(t.tables) == 2]
    variants = [v for tree in trees for v in generate_left_variants(graph, tree)]
    assert len(variants) == 6
    found = {(v.edges[0].parent_table, v.edges[0].child_table) for v in variants}
    assert found == EXPECTED_LEFT_EDGES
    assert all(v.edges[0].join_type is JoinType.LEFT for v in variants)
    assert all(v.root == v.edges[0].parent_table for v in variants)


def test_no_variant_marks_an_ineligible_edge_left(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    for tree in find_all_join_trees(graph, 5):
        for variant in generate_left_variants(graph, tree):
            for edge in variant.edges:
                if edge.join_type is JoinType.LEFT:
                    assert is_tree_edge_outer_eligible(graph, edge)
                    assert (edge.parent_table, edge.child_table) != (
                        "order_items",
                        "products",
                    )


def test_input_trees_are_unchanged(joins_shop_schema: ConnectionSettings) -> None:
    graph = shop_without_employee(joins_shop_schema)
    trees = find_all_join_trees(graph, 3)
    snapshot = [(t.root, t.tables, t.edges) for t in trees]
    for tree in trees:
        generate_left_variants(graph, tree)
    assert [(t.root, t.tables, t.edges) for t in trees] == snapshot
