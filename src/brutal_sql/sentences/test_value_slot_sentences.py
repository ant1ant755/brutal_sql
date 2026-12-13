"""Sentences for value-slot variants (ANT-88), no database."""

import pytest

from brutal_sql.graph import (
    JoinType,
    TableColumn,
    ValueSlot,
    ValueSlotVariant,
    value_slot_variants,
)
from brutal_sql.sentences import (
    BLANK,
    OPERATOR_WORDS,
    SkeletonSentenceError,
    SlotPhrase,
    ValueSlotSentence,
    value_slot_phrase,
    value_slot_sentences,
)
from brutal_sql.sentences.test_derived_sentences import GRAPH, one_edge_tree

COUNT = TableColumn("orders_by_customer", "count_orders")


def count_variant() -> ValueSlotVariant:
    """customer SEMI orders_by_customer with a slot on count_orders."""
    tree = one_edge_tree(GRAPH, "orders_by_customer", JoinType.SEMI)
    [variant] = value_slot_variants(GRAPH, tree)
    return variant


def test_greater_than_example_is_produced_exactly() -> None:
    first = value_slot_sentences(GRAPH, count_variant())[0]
    assert first == ValueSlotSentence(
        ">", "customer with number of orders greater than ___."
    )


def test_one_sentence_per_operator_with_its_words() -> None:
    sentences = value_slot_sentences(GRAPH, count_variant())
    assert sentences == [
        ValueSlotSentence(">", "customer with number of orders greater than ___."),
        ValueSlotSentence(">=", "customer with number of orders at least ___."),
        ValueSlotSentence("<", "customer with number of orders less than ___."),
        ValueSlotSentence("<=", "customer with number of orders at most ___."),
        ValueSlotSentence("=", "customer with number of orders equal to ___."),
        ValueSlotSentence("<>", "customer with number of orders not equal to ___."),
    ]


def test_agg_slot_column_names_the_measure() -> None:
    tree = one_edge_tree(GRAPH, "orders_by_customer__total_amount", JoinType.SEMI)
    [variant] = value_slot_variants(GRAPH, tree)
    assert value_slot_sentences(GRAPH, variant)[1].sentence == (
        "customer with aggregate of total amount of orders at least ___."
    )


def test_restricted_operators_give_only_their_sentences() -> None:
    variant = count_variant()
    slot = ValueSlot("value1", COUNT, operators=("<",))
    restricted = ValueSlotVariant(variant.tree, (slot,))
    assert [s.operator for s in value_slot_sentences(GRAPH, restricted)] == ["<"]


def test_value_slot_phrase_uses_the_blank() -> None:
    phrase = value_slot_phrase(GRAPH, "customer", SlotPhrase(COUNT, "<="))
    assert phrase == f"customer with number of orders {OPERATOR_WORDS['<=']} {BLANK}"


@pytest.mark.parametrize("operator", ["!=", "", "greater", None])
def test_unknown_operator_raises(operator: object) -> None:
    with pytest.raises(SkeletonSentenceError, match="operators"):
        value_slot_phrase(GRAPH, "customer", SlotPhrase(COUNT, operator))


def test_not_a_slot_phrase_raises() -> None:
    with pytest.raises(SkeletonSentenceError, match="operators"):
        value_slot_phrase(GRAPH, "customer", (COUNT, ">"))


@pytest.mark.parametrize("variant", [None, "customer", count_variant().tree])
def test_not_a_variant_raises(variant: object) -> None:
    with pytest.raises(SkeletonSentenceError, match="not a ValueSlotVariant"):
        value_slot_sentences(GRAPH, variant)


def test_not_a_graph_raises() -> None:
    with pytest.raises(SkeletonSentenceError, match="not a Graph"):
        value_slot_sentences(None, count_variant())


def test_two_slots_raise() -> None:
    variant = count_variant()
    slots = (variant.value_slots[0], ValueSlot("value2", COUNT))
    with pytest.raises(SkeletonSentenceError, match="exactly one value slot"):
        value_slot_sentences(GRAPH, ValueSlotVariant(variant.tree, slots))


@pytest.mark.parametrize("join_type", [JoinType.INNER, JoinType.LEFT, JoinType.ANTI])
def test_slot_not_behind_a_semi_edge_raises(join_type: JoinType) -> None:
    tree = one_edge_tree(GRAPH, "orders_by_customer", join_type)
    variant = ValueSlotVariant(tree, (ValueSlot("value1", COUNT),))
    with pytest.raises(SkeletonSentenceError, match="behind a SEMI edge"):
        value_slot_sentences(GRAPH, variant)
