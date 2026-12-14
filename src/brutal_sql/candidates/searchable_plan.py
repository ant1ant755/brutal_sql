"""Plan the searchable build: every kind of candidate, counted first (ANT-117).

build_candidates(..., searchable=True) adds what the default build leaves
out, so the question can find it:

* the trees whose derived nodes have AGG slots (candidate_trees_of with
  keep_slotted), their {aggN} markers numbered apart across the tree;
* the value-slot candidates (pattern 7) of value_slot_trees: every join
  variant except those that never return a row. A tree that
  unique_derived_trees drops as a repeat, customer SEMI orders_by_customer,
  is kept here, because a value slot on the summary ("more than ___
  orders") makes it a query of its own. The variants are filtered in
  value_slot_candidates.py;
* two recursive candidates per mirror node (pattern 16).

All of them are counted before the trees' aggregation shapes are generated,
so the run stops with CandidateLimitError as soon as it passes
max_candidates, as the default build does.
"""

from typing import NamedTuple

from brutal_sql.candidates.candidate_count import (
    Caps,
    PlannedTree,
    candidate_trees_of,
    plan_trees,
    require_caps,
)
from brutal_sql.candidates.value_slot_candidates import value_slot_candidate_count
from brutal_sql.flow.join_trees import find_all_join_variants
from brutal_sql.graph import (
    Graph,
    JoinTree,
    RecursiveDirection,
    contradicts_its_source,
)


class SearchablePlan(NamedTuple):
    """The planned trees, the value-slot trees, and the extra candidates."""

    trees: list[PlannedTree]
    value_slot_trees: list[JoinTree]
    extra_count: int


def plan_searchable_candidates(graph: Graph, caps: Caps) -> SearchablePlan:
    """Return the searchable build's trees and counts (module docstring).

    Raises CandidateLimitError as soon as the count passes
    caps.max_candidates, before any candidate is built; GraphError for a bad
    cap or max_candidates.
    """
    require_caps(caps)
    variants = find_all_join_variants(graph, caps.max_tables)
    trees = candidate_trees_of(graph, variants, keep_slotted=True)
    value_trees = value_slot_trees(graph, variants)
    extra = searchable_extra_count(graph, value_trees)
    return SearchablePlan(plan_trees(graph, caps, trees, extra), value_trees, extra)


def value_slot_trees(graph: Graph, variants: list[JoinTree]) -> list[JoinTree]:
    """Return the variants that can return a row (not contradicts_its_source)."""
    return [tree for tree in variants if not contradicts_its_source(graph, tree)]


def searchable_extra_count(graph: Graph, value_trees: list[JoinTree]) -> int:
    """Return the value-slot candidates of value_trees plus two per mirror."""
    mirrors = sum(1 for node in graph.nodes if node.is_mirror)
    value_slots = sum(value_slot_candidate_count(graph, t) for t in value_trees)
    return value_slots + mirrors * len(RecursiveDirection)
