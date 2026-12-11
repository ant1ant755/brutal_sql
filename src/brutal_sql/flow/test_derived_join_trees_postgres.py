"""Definition of done for ANT-82 on joins_shop: join trees with derived nodes.

The e-commerce tables of joins_shop (employee and its mirror left out) are
extended with their derived nodes for max_aggs=1, then join trees are
generated up to 5 tables. Never skipped: start the database with
`docker compose up -d`.
"""

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import (
    count_join_trees,
    estimate_candidates,
    find_all_join_trees,
    find_all_join_variants,
    generate_aggregation_shapes,
    shape_bound,
)
from brutal_sql.flow.test_join_report_postgres import EXPECTED
from brutal_sql.flow.test_join_subsets_postgres import shop_without_employee
from brutal_sql.graph import (
    Graph,
    JoinTree,
    JoinType,
    canonical_key,
    derived_nodes_in,
    generate_derived_nodes,
    has_derived_node,
)

pytestmark = pytest.mark.postgres

TRIO = ("complaints_by_customer", "customer", "orders_by_customer")
THREE_SUMMARIES = (
    "complaints_by_customer",
    "customer",
    "order_items_by_order",
    "orders",
    "orders_by_customer",
)


def extended_shop(settings: ConnectionSettings) -> Graph:
    """The e-commerce tables of joins_shop plus their derived nodes."""
    return generate_derived_nodes(shop_without_employee(settings), 1)


def sorted_tables(tree: JoinTree) -> tuple[str, ...]:
    return tuple(sorted(tree.tables))


def test_two_summaries_per_customer_are_generated(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = extended_shop(joins_shop_schema)
    trio = [t for t in find_all_join_variants(graph, 3) if sorted_tables(t) == TRIO]
    assert any(
        all(edge.join_type is JoinType.INNER for edge in tree.edges) for tree in trio
    )
    assert any(
        edge.join_type is JoinType.LEFT and edge.parent_table == "customer"
        for tree in trio
        for edge in tree.edges
    )


def test_no_tree_breaks_a_derived_node_cap(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = extended_shop(joins_shop_schema)
    trees = find_all_join_trees(graph, 5)
    assert any(has_derived_node(graph, tree) for tree in trees)
    for tree in trees:
        derived = derived_nodes_in(graph, tree.tables)
        sources = {node.derived_from.source_table for node in derived}
        assert len(derived) <= 2 and len(sources) == len(derived)


def test_three_summaries_appear_only_with_a_cap_of_three(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = extended_shop(joins_shop_schema)
    two = {sorted_tables(tree) for tree in find_all_join_trees(graph, 5)}
    three = find_all_join_trees(graph, 5, max_derived_per_tree=3)
    assert THREE_SUMMARIES not in two
    assert THREE_SUMMARIES in {sorted_tables(tree) for tree in three}


def test_trees_without_summaries_are_exactly_the_316_m1_trees(
    joins_shop_schema: ConnectionSettings,
) -> None:
    plain = find_all_join_variants(shop_without_employee(joins_shop_schema), 5)
    graph = extended_shop(joins_shop_schema)
    trees = find_all_join_variants(graph, 5)
    kept = [tree for tree in trees if not has_derived_node(graph, tree)]
    assert len(kept) == 316
    assert [canonical_key(t) for t in kept] == [canonical_key(t) for t in plain]


def test_report_keeps_the_m1_counts_and_adds_derived_trees(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = extended_shop(joins_shop_schema)
    rows = count_join_trees(graph, 5)
    assert count_join_trees(graph, 5, max_derived_per_tree=0) == EXPECTED
    assert [row.total - row.with_derived for row in rows] == [
        row.total for row in EXPECTED
    ]
    assert rows[0].with_derived == 0
    assert all(row.with_derived > 0 for row in rows[1:])


@pytest.mark.parametrize(("max_groupby", "max_aggs"), [(1, 1), (2, 2)])
def test_estimate_is_never_below_the_real_count_on_derived_trees(
    joins_shop_schema: ConnectionSettings, max_groupby: int, max_aggs: int
) -> None:
    graph = extended_shop(joins_shop_schema)
    trees = find_all_join_variants(graph, 5)
    derived = [tree for tree in trees if has_derived_node(graph, tree)]
    assert derived
    for tree in derived:
        real = len(generate_aggregation_shapes(graph, tree, max_groupby, max_aggs))
        assert shape_bound(graph, tree, max_groupby, max_aggs) >= real
    rows = estimate_candidates(graph, 5, max_groupby, max_aggs)
    assert sum(row.join_trees for row in rows) == len(trees)
    assert sum(row.derived_trees for row in rows) == len(derived)
