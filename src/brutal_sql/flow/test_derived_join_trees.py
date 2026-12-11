"""Join trees, count report and size estimate with derived nodes (no database)."""

from collections import Counter

import pytest

from brutal_sql.flow import (
    JoinCountRow,
    count_join_trees,
    estimate_candidates,
    find_all_join_trees,
    find_all_join_variants,
    format_join_counts,
    generate_aggregation_shapes,
    shape_bound,
)
from brutal_sql.graph import (
    Graph,
    GraphError,
    JoinTree,
    JoinType,
    canonical_key,
    derived_nodes_in,
    has_derived_node,
)
from brutal_sql.graph.test_derived_tree_caps import base_shop, extended_shop

TRIO = ("complaints_by_customer", "customer", "orders_by_customer")


def table_sets(trees: list[JoinTree]) -> set[tuple[str, ...]]:
    return {tuple(sorted(tree.tables)) for tree in trees}


def tree_degrees(tree: JoinTree) -> Counter[str]:
    return Counter(
        table for edge in tree.edges for table in (edge.parent_table, edge.child_table)
    )


def derived_sources(graph: Graph, tree: JoinTree) -> list[str]:
    return [
        node.derived_from.source_table for node in derived_nodes_in(graph, tree.tables)
    ]


def test_two_summaries_of_customer_are_generated() -> None:
    graph = extended_shop()
    trees = find_all_join_variants(graph, 3)
    trio = [tree for tree in trees if tuple(sorted(tree.tables)) == TRIO]
    join_types = {edge.join_type for tree in trio for edge in tree.edges}
    assert {JoinType.INNER, JoinType.LEFT} <= join_types


@pytest.mark.parametrize("cap", [0, 1, 2, 3])
def test_every_tree_keeps_the_caps(cap: int) -> None:
    graph = extended_shop()
    for tree in find_all_join_variants(graph, 5, max_derived_per_tree=cap):
        sources = derived_sources(graph, tree)
        assert len(sources) <= cap
        assert len(set(sources)) == len(sources)
        assert len(sources) < len(tree.tables)


def test_a_cap_of_three_adds_trees_with_three_summaries() -> None:
    graph = extended_shop()
    two = find_all_join_trees(graph, 5)
    three = find_all_join_trees(graph, 5, max_derived_per_tree=3)
    most = max(len(derived_nodes_in(graph, tree.tables)) for tree in three)
    assert max(len(derived_nodes_in(graph, tree.tables)) for tree in two) == 2
    assert most == 3 and len(three) > len(two)


def test_every_derived_node_is_a_leaf() -> None:
    graph = extended_shop()
    for tree in find_all_join_variants(graph, 5):
        degrees = tree_degrees(tree)
        for node in derived_nodes_in(graph, tree.tables):
            assert degrees[node.name] == 1


def test_no_tree_is_a_summary_on_its_own() -> None:
    graph = extended_shop()
    singles = find_all_join_trees(graph, 1)
    assert [tree.tables for tree in singles] == [
        ("complaints",),
        ("customer",),
        ("order_items",),
        ("orders",),
    ]


def test_trees_without_summaries_are_the_plain_trees() -> None:
    plain = find_all_join_variants(base_shop(), 4)
    graph = extended_shop()
    kept = [
        t for t in find_all_join_variants(graph, 4) if not has_derived_node(graph, t)
    ]
    assert [canonical_key(tree) for tree in kept] == [
        canonical_key(tree) for tree in plain
    ]


def test_a_cap_of_zero_gives_exactly_the_plain_trees() -> None:
    plain = find_all_join_variants(base_shop(), 4)
    capped = find_all_join_variants(extended_shop(), 4, max_derived_per_tree=0)
    assert [canonical_key(t) for t in capped] == [canonical_key(t) for t in plain]


@pytest.mark.parametrize("cap", [-1, True, 1.5, "2"])
def test_flows_reject_an_invalid_cap(cap: object) -> None:
    graph = extended_shop()
    for flow in (find_all_join_trees, find_all_join_variants, count_join_trees):
        with pytest.raises(GraphError, match="max_derived_per_tree"):
            flow(graph, 2, max_derived_per_tree=cap)
    with pytest.raises(GraphError, match="max_derived_per_tree"):
        estimate_candidates(graph, 2, 1, 1, max_derived_per_tree=cap)


def test_report_counts_trees_with_summaries_per_size() -> None:
    graph = extended_shop()
    rows = count_join_trees(graph, 3)
    trees = find_all_join_variants(graph, 3)
    for row in rows:
        sized = [tree for tree in trees if len(tree.tables) == row.tables]
        assert row.with_derived == sum(has_derived_node(graph, t) for t in sized)
    assert rows[0].with_derived == 0
    assert rows[1].with_derived > 0


def test_report_without_summaries_has_zero_derived_trees() -> None:
    rows = count_join_trees(base_shop(), 3)
    assert all(row.with_derived == 0 for row in rows)
    assert rows == count_join_trees(extended_shop(), 3, max_derived_per_tree=0)


def test_format_adds_the_derived_column_only_when_needed() -> None:
    rows = [JoinCountRow(1, 4, 4), JoinCountRow(2, 9, 3, 2, 2, 2, 5)]
    lines = format_join_counts(rows).split("\n")
    assert lines[0].split()[-2:] == ["With", "derived"]
    assert lines[2].split() == ["2", "9", "3", "2", "2", "2", "5"]
    assert lines[3].split() == ["All", "13"]
    plain = format_join_counts([JoinCountRow(1, 4, 4)]).split("\n")
    assert "derived" not in plain[0]


def test_estimate_rows_count_the_trees_with_summaries() -> None:
    graph = extended_shop()
    rows = estimate_candidates(graph, 3, 1, 1)
    trees = find_all_join_variants(graph, 3)
    assert sum(row.join_trees for row in rows) == len(trees)
    derived = sum(has_derived_node(graph, tree) for tree in trees)
    assert sum(row.derived_trees for row in rows) == derived > 0


@pytest.mark.parametrize(("max_groupby", "max_aggs"), [(1, 1), (2, 2)])
def test_estimate_is_never_below_the_real_shape_count(
    max_groupby: int, max_aggs: int
) -> None:
    graph = extended_shop()
    for tree in find_all_join_variants(graph, 5):
        real = len(generate_aggregation_shapes(graph, tree, max_groupby, max_aggs))
        assert shape_bound(graph, tree, max_groupby, max_aggs) >= real
