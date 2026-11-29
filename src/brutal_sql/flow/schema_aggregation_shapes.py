"""Every aggregation shape of a whole schema, guarded by a size limit.

Before any shape is built, the run is estimated from counts alone
(size_estimate). When the estimated number of candidates (join trees plus
shapes) is over max_candidates, the run stops with an error that names the
caps to lower.
"""

from brutal_sql.flow.aggregation_shapes import NamedShape, generate_aggregation_shapes
from brutal_sql.flow.join_trees import find_all_join_variants
from brutal_sql.flow.size_estimate import (
    MAX_CANDIDATES,
    estimate_trees,
    require_max_candidates,
)
from brutal_sql.graph import Graph, GraphError, JoinTree
from brutal_sql.graph.group_by_sets import require_cap


class CandidateLimitError(GraphError):
    """Raised when a run's estimated candidates are over max_candidates."""


def check_candidate_limit(
    graph: Graph,
    max_tables: int,
    max_groupby: int,
    max_aggs: int,
    max_candidates: int = MAX_CANDIDATES,
) -> list[JoinTree]:
    """Return the join trees of a run whose estimate is within max_candidates.

    Raises CandidateLimitError, without building any shape, when the estimate
    is over max_candidates, and GraphError for a bad cap or max_candidates.
    """
    require_max_candidates(max_candidates)
    require_cap(max_groupby, "max_groupby")
    require_cap(max_aggs, "max_aggs")
    trees = find_all_join_variants(graph, max_tables)
    rows = estimate_trees(graph, trees, max_groupby, max_aggs)
    estimate = sum(row.total for row in rows)
    if estimate > max_candidates:
        raise CandidateLimitError(
            f"estimated {estimate:,} candidates is over max_candidates "
            f"{max_candidates:,}: lower max_tables ({max_tables}), max_groupby "
            f"({max_groupby}) or max_aggs ({max_aggs}), or raise max_candidates"
        )
    return trees


def generate_schema_aggregation_shapes(
    graph: Graph,
    max_tables: int,
    max_groupby: int,
    max_aggs: int,
    max_candidates: int = MAX_CANDIDATES,
) -> list[NamedShape]:
    """Return the aggregation shapes of every join tree of 1 to max_tables tables.

    Raises CandidateLimitError, before building any shape, when the estimate
    is over max_candidates, and GraphError for a bad cap or max_candidates.
    """
    trees = check_candidate_limit(
        graph, max_tables, max_groupby, max_aggs, max_candidates
    )
    return [
        shape
        for tree in trees
        for shape in generate_aggregation_shapes(graph, tree, max_groupby, max_aggs)
    ]
