"""Unit tests for find_all_join_variants (no database)."""

import pytest

from brutal_sql.flow import find_all_join_trees, find_all_join_variants
from brutal_sql.graph import GraphError, canonical_key
from brutal_sql.graph.test_join_tree import make_graph


def test_one_tree_per_key_covering_every_inner_tree() -> None:
    graph = make_graph()
    variants = find_all_join_variants(graph, 3)
    keys = [canonical_key(variant) for variant in variants]
    assert len(keys) == len(set(keys))
    inner_keys = {canonical_key(tree) for tree in find_all_join_trees(graph, 3)}
    assert inner_keys <= set(keys)


def test_sizes_come_in_order() -> None:
    sizes = [len(variant.tables) for variant in find_all_join_variants(make_graph(), 4)]
    assert sizes == sorted(sizes) and sizes[0] == 1


@pytest.mark.parametrize("bad_value", [0, -1, 1.5, "3", None, True])
def test_bad_max_tables_raises(bad_value: object) -> None:
    with pytest.raises(GraphError, match="max_tables"):
        find_all_join_variants(make_graph(), bad_value)  # type: ignore[arg-type]
