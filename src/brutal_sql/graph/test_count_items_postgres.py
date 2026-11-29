"""Definition of done for ANT-54 on joins_shop, with keys from the database.

Never skipped: start the database with `docker compose up -d`.
"""

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import fetch_schema_graph, find_all_join_variants
from brutal_sql.graph import (
    CountItem,
    JoinType,
    aggregate_item_sets,
    count_items,
    find_spanning_trees,
    output_tables,
)
from brutal_sql.graph.serialization import graph_from_json, graph_to_json

pytestmark = pytest.mark.postgres


def test_customer_join_orders_counts_both_ids(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    tree = find_spanning_trees(graph, ["customer", "orders"])[0]
    assert count_items(graph, tree) == [
        CountItem("customer", "id"),
        CountItem("orders", "id"),
    ]


def test_primary_keys_come_from_the_database_and_round_trip(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    assert all(node.primary_key == ("id",) for node in graph.nodes)
    restored = graph_from_json(graph_to_json(graph))
    assert [n.primary_key for n in restored.nodes] == [
        n.primary_key for n in graph.nodes
    ]


def test_max_aggs_two_caps_slots_and_counts_on_every_tree(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    for tree in find_all_join_variants(graph, 3):
        outputs = set(output_tables(tree))
        for slots, counts in aggregate_item_sets(graph, tree, 2):
            assert len(slots) + len(counts) <= 2
            assert all(item.table in outputs for item in counts)


def test_no_count_on_a_table_inside_an_anti_or_semi_branch(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    checked = 0
    for tree in find_all_join_variants(graph, 3):
        filtered = {
            edge.child_table
            for edge in tree.edges
            if edge.join_type in (JoinType.ANTI, JoinType.SEMI)
        }
        if filtered:
            assert not filtered & {item.table for item in count_items(graph, tree)}
            checked += 1
    assert checked > 0
