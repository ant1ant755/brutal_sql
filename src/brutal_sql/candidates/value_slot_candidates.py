"""Value-slot candidates: filter on a summary, pattern 7 (ANT-117).

"Customers with more than 3 orders" is customer SEMI orders_by_customer with
a value slot on count_orders (graph/value_filters.py). Each value-slot
variant of a tree gives one candidate per operator its slot allows, because
the question picks the operator by its words (sentences/value_slots.py):

    customer with number of orders greater than ___.
    WHERE EXISTS (... AND "orders_by_customer"."count_orders" {op1} {value1})

A variant is kept only when its slotted summary is the tree's one filtering
derived node: any other summary inside an ANTI or SEMI branch reads as its
source table, so customer SEMI complaints_by_customer plus a slotted
orders_by_customer is the same query as customer SEMI complaints plus it
(searchable_variants).

The candidate's value slot allows only its own operator, so filling it
(candidates/filling.py) can only write that operator; the value is always a
bound parameter. The SELECT is the tree's full SELECT (build_join_sql).

Ids: ``<tree key>/s<n>/<operator name>/r:<root>``, n counting the tree's
variants from 1 and the operator named gt, ge, lt, le, eq or ne.
"""

import dataclasses

from brutal_sql.candidates.model import Candidate, CandidateError
from brutal_sql.candidates.output_columns import plain_output_columns
from brutal_sql.flow.aggregation_shapes import tree_key_text
from brutal_sql.graph import (
    Graph,
    JoinTree,
    TableColumn,
    ValueSlotVariant,
    filtering_derived_nodes,
    output_tables,
    value_slot_variants,
)
from brutal_sql.sentences import value_slot_sentences
from brutal_sql.sql import build_value_slot_sql
from brutal_sql.sql.aggregation_builder import SLOT_PATTERN

OPERATOR_NAMES = {">": "gt", ">=": "ge", "<": "lt", "<=": "le", "=": "eq", "<>": "ne"}
"""The name of each operator in a candidate id."""


def value_slot_candidates(graph: Graph, tree: JoinTree) -> list[Candidate]:
    """Return the value-slot candidates of tree: each variant x each operator.

    Returns [] for a tree with no SEMI edge to a derived node. Raises
    CandidateError if tree is not a JoinTree, and the sentence and SQL errors
    for a tree that cannot be read or built.
    """
    if not isinstance(tree, JoinTree):
        raise CandidateError(f"not a JoinTree: {tree!r}")
    return [
        candidate
        for number, variant in enumerate(searchable_variants(graph, tree), start=1)
        for candidate in variant_candidates(graph, variant, number)
    ]


def value_slot_candidate_count(graph: Graph, tree: JoinTree) -> int:
    """Return how many candidates value_slot_candidates makes, without them."""
    return sum(
        len(variant.value_slots[0].operators)
        for variant in searchable_variants(graph, tree)
    )


def searchable_variants(graph: Graph, tree: JoinTree) -> list[ValueSlotVariant]:
    """Return the value-slot variants of tree whose summary is its only filter.

    A variant whose tree has another filtering derived node repeats the
    variant of the tree with that node's source instead (module docstring).
    Raises JoinTreeError if tree is not a JoinTree.
    """
    filtering = set(filtering_derived_nodes(graph, tree))
    return [
        variant
        for variant in value_slot_variants(graph, tree)
        if filtering == {slot.column.table for slot in variant.value_slots}
    ]


def variant_candidates(
    graph: Graph, variant: ValueSlotVariant, number: int
) -> list[Candidate]:
    """Return one candidate per operator of a one-slot variant, in order.

    number is the variant's number in its tree (s<number> in the id).
    Raises SkeletonSentenceError for a variant that is not a one-slot
    ValueSlotVariant on a summary behind a SEMI edge, and SqlBuildError for
    SQL that cannot be built.
    """
    sentences = value_slot_sentences(graph, variant)
    template = build_value_slot_sql(graph, variant)
    tree = variant.tree
    tree_key = tree_key_text(tree)
    aggs = tuple(SLOT_PATTERN.findall(template.sql))
    columns = full_output_columns(graph, tree)
    slot = variant.value_slots[0]
    return [
        Candidate(
            f"{tree_key}/s{number}/{OPERATOR_NAMES[each.operator]}/r:{tree.root}",
            each.sentence,
            template.sql,
            (*aggs, slot.slot_id),
            tree_key,
            "",
            columns,
            (dataclasses.replace(slot, operators=(each.operator,)),),
        )
        for each in sentences
    ]


def full_output_columns(graph: Graph, tree: JoinTree) -> tuple[str, ...]:
    """Return the names of every column build_join_sql selects for tree."""
    columns = [
        TableColumn(table, attribute.name)
        for table in output_tables(tree)
        for attribute in graph.get_node(table).attributes
    ]
    return plain_output_columns(graph, tree, columns)
