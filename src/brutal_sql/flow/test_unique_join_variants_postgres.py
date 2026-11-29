"""Definition of done for ANT-39: one join tree per distinct query.

Never skipped: start the database with `docker compose up -d`.
"""

from collections import Counter

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import fetch_schema_graph, find_all_join_variants
from brutal_sql.flow.test_join_subsets_postgres import shop_without_employee
from brutal_sql.graph import (
    JoinType,
    canonical_key,
    find_spanning_trees,
    generate_join_variants,
)

pytestmark = pytest.mark.postgres


def test_left_from_either_side_of_a_nullable_key_gives_two_keys(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    tree = find_spanning_trees(graph, ["complaints", "orders"])[0]
    lefts = [
        variant
        for variant in generate_join_variants(graph, tree)
        if variant.edges[0].join_type is JoinType.LEFT
    ]
    assert sorted(variant.root for variant in lefts) == ["complaints", "orders"]
    assert canonical_key(lefts[0]) != canonical_key(lefts[1])
    assert lefts[0].edges[0].edge_id == lefts[1].edges[0].edge_id


def test_no_two_unique_trees_share_a_key(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    trees = find_all_join_variants(graph, 5)
    keys = [canonical_key(tree) for tree in trees]
    assert trees and len(keys) == len(set(keys))


def test_the_order_is_the_same_across_runs(
    joins_shop_schema: ConnectionSettings,
) -> None:
    first = find_all_join_variants(fetch_schema_graph(joins_shop_schema), 4)
    second = find_all_join_variants(fetch_schema_graph(joins_shop_schema), 4)
    assert first == second


def test_distinct_queries_per_size_without_employee(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    trees = find_all_join_variants(graph, 5)
    sizes = Counter(len(tree.tables) for tree in trees)
    assert [sizes[n] for n in range(1, 6)] == [5, 23, 73, 119, 96]
    assert len(trees) == 316
