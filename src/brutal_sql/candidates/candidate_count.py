"""Count a run's candidates exactly before any candidate is built.

The M2.09 size estimate counts each plain join tree once and bounds the
aggregation shapes from above, so it can let through a run far over
max_candidates (many attribute variants) or refuse one that fits (fewer real
shapes than the bound). This module counts what build_candidates makes:

* plain candidates of a tree: the subjects tree_sentences walks from, times
  the attribute variants, Σ C(phrasable columns, 0..max_attrs). Counted
  from the graph alone; no sentence or SQL is built;
* aggregation candidates of a tree: its aggregation shapes, generated tree by
  tree and kept for the build.

The trees are candidate_trees: the join variants, less the duplicate and the
not yet buildable trees of derived nodes (M4.10), and the trees that can
never return a joined row (ANT-90).

The searchable build (searchable_plan.py, ANT-117) plans its trees with
plan_trees too, counting its value-slot and recursive candidates first.

The plain counts are checked first. Shapes are then generated one tree at a
time with a running total, and the count stops with CandidateLimitError as
soon as it passes max_candidates, so a run over the cap does no more work than
the cap allows, and a run within it is never refused.
"""

from math import comb
from typing import NamedTuple

from brutal_sql.flow.aggregation_shapes import NamedShape, generate_aggregation_shapes
from brutal_sql.flow.join_trees import find_all_join_variants
from brutal_sql.flow.schema_aggregation_shapes import CandidateLimitError
from brutal_sql.flow.size_estimate import require_max_candidates
from brutal_sql.graph import (
    Graph,
    JoinTree,
    contradicts_its_source,
    derived_nodes_in,
    unique_derived_trees,
)
from brutal_sql.graph.group_by_sets import require_cap
from brutal_sql.sentences import phrasable_columns, sentence_subjects


class PlannedTree(NamedTuple):
    """A join tree with its plain candidate count and its aggregation shapes."""

    tree: JoinTree
    plain_count: int
    shapes: list[NamedShape]


class Caps(NamedTuple):
    """The caps of one run, as build_candidates takes them."""

    max_tables: int
    max_attrs: int
    max_groupby: int
    max_aggs: int
    max_candidates: int


def plain_candidate_count(graph: Graph, tree: JoinTree, max_attrs: int) -> int:
    """Return how many plain candidates plain_candidates makes for tree.

    That is the number of subjects times Σ C(phrasable columns, 0..max_attrs).
    Raises GraphError for a max_attrs that is not an integer of at least 0,
    and SkeletonSentenceError if graph or tree has the wrong type.
    """
    require_cap(max_attrs, "max_attrs")
    subjects = sentence_subjects(graph, tree)
    columns = len(phrasable_columns(graph, tree))
    variants = sum(comb(columns, size) for size in range(min(max_attrs, columns) + 1))
    return len(subjects) * variants


def plan_candidates(graph: Graph, caps: Caps) -> list[PlannedTree]:
    """Return every join tree of the run with its exact candidate counts.

    Raises CandidateLimitError as soon as the count passes
    caps.max_candidates, before any candidate is built; GraphError for a bad
    cap or max_candidates.
    """
    require_caps(caps)
    return plan_trees(graph, caps, candidate_trees(graph, caps.max_tables))


def plan_trees(
    graph: Graph, caps: Caps, trees: list[JoinTree], other_count: int = 0
) -> list[PlannedTree]:
    """Return trees with their exact candidate counts, within caps.

    other_count is how many candidates the run makes besides the trees'
    plain and aggregation ones (searchable_plan.py). Raises
    CandidateLimitError as soon as the count passes caps.max_candidates.
    """
    plain_counts = [plain_candidate_count(graph, t, caps.max_attrs) for t in trees]
    total = sum(plain_counts) + other_count
    _require_within(total, caps)
    planned = []
    for tree, plain_count in zip(trees, plain_counts):
        shapes = generate_aggregation_shapes(
            graph, tree, caps.max_groupby, caps.max_aggs
        )
        total += len(shapes)
        _require_within(total, caps)
        planned.append(PlannedTree(tree, plain_count, shapes))
    return planned


def candidate_trees(graph: Graph, max_tables: int) -> list[JoinTree]:
    """Return the join trees candidates are built from, in a stable order.

    These are find_all_join_variants(graph, max_tables), except on a graph
    extended with derived nodes (M4.10):

    * a tree whose derived node only filters (inside an ANTI or SEMI branch)
      is dropped when it reads the same as another tree; customer ANTI
      orders_by_customer is customer ANTI orders (unique_derived_trees);
    * a tree holding a derived node with AGG slots is left out; the
      searchable build keeps it (searchable_plan.py, ANT-117), and leaving
      it out here keeps the default build of an extended graph as it was;
    * a tree where a derived node and its own source need opposite rows is
      dropped: its join never returns a row, and an ungrouped COUNT or SUM
      over it only gives a constant 0 or NULL; customer INNER
      orders_by_customer ANTI orders (contradicts_its_source, ANT-90).

    On a graph without derived nodes the trees are exactly
    find_all_join_variants(graph, max_tables). Raises GraphError for a
    max_tables that is not a positive integer.
    """
    variants = find_all_join_variants(graph, max_tables)
    return candidate_trees_of(graph, variants, keep_slotted=False)


def candidate_trees_of(
    graph: Graph, variants: list[JoinTree], *, keep_slotted: bool
) -> list[JoinTree]:
    """Return the candidate trees among variants (see candidate_trees).

    keep_slotted keeps the trees whose derived nodes have AGG slots.
    """
    trees = unique_derived_trees(graph, variants)
    return [
        tree
        for tree in trees
        if (keep_slotted or not _has_derived_agg_slots(graph, tree))
        and not contradicts_its_source(graph, tree)
    ]


def _has_derived_agg_slots(graph: Graph, tree: JoinTree) -> bool:
    """True when a derived node of tree has AGG slots."""
    nodes = derived_nodes_in(graph, tree.tables)
    return any(node.derived_from.agg_slots for node in nodes)


def require_caps(caps: Caps) -> None:
    """Raise GraphError unless every cap and max_candidates is valid."""
    require_max_candidates(caps.max_candidates)
    require_cap(caps.max_attrs, "max_attrs")
    require_cap(caps.max_groupby, "max_groupby")
    require_cap(caps.max_aggs, "max_aggs")


def _require_within(total: int, caps: Caps) -> None:
    """Raise CandidateLimitError if total is over caps.max_candidates."""
    if total > caps.max_candidates:
        raise CandidateLimitError(
            f"at least {total:,} candidates is over max_candidates "
            f"{caps.max_candidates:,}: lower max_tables ({caps.max_tables}), "
            f"max_attrs ({caps.max_attrs}), max_groupby ({caps.max_groupby}) or "
            f"max_aggs ({caps.max_aggs}), or raise max_candidates"
        )
