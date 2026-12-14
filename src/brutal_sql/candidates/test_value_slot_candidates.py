"""Unit tests for value-slot candidates, pattern 7 (ANT-117, no database)."""

import pytest

from brutal_sql.candidates import (
    CandidateError,
    searchable_variants,
    value_slot_candidate_count,
    value_slot_candidates,
)
from brutal_sql.candidates.value_slot_candidates import (
    full_output_columns,
    variant_candidates,
)
from brutal_sql.graph import OPERATORS, JoinTree, JoinType, value_slot_variants
from brutal_sql.sentences import SkeletonSentenceError
from brutal_sql.sentences.test_derived import GRAPH, edge_to, one_edge_tree

COUNT_SQL = '"orders_by_customer"."count_orders" {op1} {value1}'
SEMI_ORDERS = one_edge_tree(GRAPH, "orders_by_customer", JoinType.SEMI)


def test_one_candidate_per_operator_with_its_own_sentence() -> None:
    candidates = value_slot_candidates(GRAPH, SEMI_ORDERS)
    assert len(candidates) == len(OPERATORS) == 6
    first = candidates[0]
    assert first.sentence == "customer with number of orders greater than ___."
    assert first.candidate_id.endswith("/s1/gt/r:customer")
    assert len({c.sentence for c in candidates}) == 6
    assert [c.value_slots[0].operators for c in candidates] == [
        (operator,) for operator in OPERATORS
    ]


def test_the_value_stays_a_marker_in_the_sql() -> None:
    for candidate in value_slot_candidates(GRAPH, SEMI_ORDERS):
        assert COUNT_SQL in candidate.sql_template
        assert candidate.slots == ("value1",)
        assert candidate.shape_id == "" and not candidate.is_aggregation


def test_output_columns_are_the_root_columns() -> None:
    candidate, *_ = value_slot_candidates(GRAPH, SEMI_ORDERS)
    assert candidate.output_columns == ("customer.id", "customer.name")
    assert full_output_columns(GRAPH, SEMI_ORDERS) == candidate.output_columns


def test_a_slotted_summary_lists_its_agg_slot_too() -> None:
    tree = one_edge_tree(GRAPH, "orders_by_customer__total_amount", JoinType.SEMI)
    candidates = value_slot_candidates(GRAPH, tree)
    assert candidates and all(c.slots == ("agg1", "value1") for c in candidates)
    assert value_slot_candidate_count(GRAPH, tree) == len(candidates)


def test_count_matches_the_candidates() -> None:
    assert value_slot_candidate_count(GRAPH, SEMI_ORDERS) == 6


@pytest.mark.parametrize("join_type", [JoinType.INNER, JoinType.LEFT, JoinType.ANTI])
def test_no_semi_edge_to_a_summary_gives_none(join_type: JoinType) -> None:
    tree = one_edge_tree(GRAPH, "orders_by_customer", join_type)
    assert value_slot_candidates(GRAPH, tree) == []
    assert value_slot_candidate_count(GRAPH, tree) == 0


def test_another_filtering_summary_drops_the_variant() -> None:
    edges = (
        edge_to(GRAPH, "customer", "orders_by_customer", JoinType.SEMI),
        edge_to(GRAPH, "customer", "complaints_by_customer", JoinType.SEMI),
    )
    tables = ("complaints_by_customer", "customer", "orders_by_customer")
    tree = JoinTree("customer", tables, edges, graph=GRAPH)
    assert len(value_slot_variants(GRAPH, tree)) == 2
    assert searchable_variants(GRAPH, tree) == []
    assert value_slot_candidates(GRAPH, tree) == []


def test_not_a_tree_raises() -> None:
    with pytest.raises(CandidateError, match="not a JoinTree"):
        value_slot_candidates(GRAPH, "customer")  # type: ignore[arg-type]


def test_not_a_variant_raises() -> None:
    with pytest.raises(SkeletonSentenceError, match="not a ValueSlotVariant"):
        variant_candidates(GRAPH, SEMI_ORDERS, 1)  # type: ignore[arg-type]
