"""Estimate how many candidates a run makes, from counts alone.

For each join tree the number of aggregation shapes is at most
sum C(groupable, 0..max_groupby) x sum C(measures + count items, 0..max_aggs):
every GROUP BY set times every set of aggregate items. The real generator
(M2.07) only drops from that (the empty shape, fan-out, a counted group
column), so the bound is never below the real count. No shape is built.
"""

from dataclasses import dataclass
from math import comb

from brutal_sql.flow.join_trees import find_all_join_variants
from brutal_sql.graph import (
    DEFAULT_MAX_DERIVED_PER_TREE,
    Graph,
    GraphError,
    JoinTree,
    count_items,
    eligible_group_columns,
    has_derived_node,
    measure_columns,
    require_max_derived_per_tree,
)
from brutal_sql.graph.group_by_sets import require_cap

MAX_CANDIDATES = 1_000_000


@dataclass(frozen=True)
class SizeEstimateRow:
    """Join trees and an upper bound on aggregation shapes for one tree size.

    derived_trees counts the join trees that hold at least one derived node.
    """

    tables: int
    join_trees: int
    shape_bound: int
    derived_trees: int = 0

    @property
    def total(self) -> int:
        """Join trees plus the shape bound: the candidates of this size."""
        return self.join_trees + self.shape_bound


def shape_bound(graph: Graph, tree: JoinTree, max_groupby: int, max_aggs: int) -> int:
    """Return the upper bound on aggregation shapes for one tree.

    Raises GraphError if a cap is not an integer of at least 0.
    """
    require_cap(max_groupby, "max_groupby")
    require_cap(max_aggs, "max_aggs")
    groupable = len(eligible_group_columns(graph, tree))
    items = len(measure_columns(graph, tree)) + len(count_items(graph, tree))
    return _choose_up_to(groupable, max_groupby) * _choose_up_to(items, max_aggs)


def estimate_trees(
    graph: Graph, trees: list[JoinTree], max_groupby: int, max_aggs: int
) -> list[SizeEstimateRow]:
    """Return one row per tree size present in trees, smallest first."""
    by_size: dict[int, list[JoinTree]] = {}
    for tree in trees:
        by_size.setdefault(len(tree.tables), []).append(tree)
    return [
        SizeEstimateRow(
            size,
            len(sized),
            sum(shape_bound(graph, tree, max_groupby, max_aggs) for tree in sized),
            sum(1 for tree in sized if has_derived_node(graph, tree)),
        )
        for size, sized in sorted(by_size.items())
    ]


def estimate_candidates(
    graph: Graph,
    max_tables: int,
    max_groupby: int,
    max_aggs: int,
    *,
    max_derived_per_tree: int = DEFAULT_MAX_DERIVED_PER_TREE,
) -> list[SizeEstimateRow]:
    """Return the size estimate per tree size 1 to max_tables.

    Raises GraphError for a max_tables that is not a positive integer or a
    cap that is not an integer of at least 0.
    """
    require_cap(max_groupby, "max_groupby")
    require_cap(max_aggs, "max_aggs")
    require_max_derived_per_tree(max_derived_per_tree)
    trees = find_all_join_variants(
        graph, max_tables, max_derived_per_tree=max_derived_per_tree
    )
    return estimate_trees(graph, trees, max_groupby, max_aggs)


def require_max_candidates(value: object) -> None:
    """Raise GraphError unless value is an integer of at least 1."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise GraphError(
            f"max_candidates must be an integer of at least 1, got {value!r}"
        )


def _choose_up_to(count: int, cap: int) -> int:
    """Return C(count, 0) + C(count, 1) + ... + C(count, min(cap, count))."""
    return sum(comb(count, size) for size in range(min(cap, count) + 1))
