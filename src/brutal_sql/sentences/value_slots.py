"""Sentences for value-slot variants: one per operator the slot allows (M4.10).

"Customers with more than 3 orders" is customer SEMI orders_by_customer with
a value slot on count_orders (graph/value_filters.py). The question picks the
operator by its words, so each allowed operator gets its own sentence, and the
value stays a blank:

    customer with number of orders greater than ___.
    customer with number of orders at least ___.
    ...

The operator words are derived.OPERATOR_WORDS. The candidate records do not
hold value slots yet (M5), so these sentences are built on their own.
"""

from typing import NamedTuple

from brutal_sql.graph import Graph, ValueSlotVariant, value_slot_columns
from brutal_sql.sentences.derived import SlotPhrase
from brutal_sql.sentences.errors import SkeletonSentenceError
from brutal_sql.sentences.skeleton import slotted_sentence


class ValueSlotSentence(NamedTuple):
    """One sentence of a value-slot variant, for one operator."""

    operator: str
    sentence: str


def value_slot_sentences(
    graph: Graph, variant: ValueSlotVariant
) -> list[ValueSlotSentence]:
    """Return one sentence per operator of the variant's value slot, in order.

    customer SEMI orders_by_customer with a slot on count_orders gives
    ValueSlotSentence(">", "customer with number of orders greater than
    ___."), then ">=", "<", "<=", "=" and "<>". Raises SkeletonSentenceError if
    variant is not a ValueSlotVariant with exactly one slot, or the slot
    is not on a COUNT or AGG column behind a SEMI edge, and as
    skeleton_sentence does.
    """
    if not isinstance(graph, Graph):
        raise SkeletonSentenceError(f"not a Graph: {graph!r}")
    if not isinstance(variant, ValueSlotVariant):
        raise SkeletonSentenceError(f"not a ValueSlotVariant: {variant!r}")
    if len(variant.value_slots) != 1:
        raise SkeletonSentenceError(
            f"a variant needs exactly one value slot, has {len(variant.value_slots)}"
        )
    slot = variant.value_slots[0]
    if slot.column not in value_slot_columns(graph, variant.tree):
        raise SkeletonSentenceError(
            f"value slot on {slot.column} is not on a derived node behind a SEMI edge"
        )
    return [
        ValueSlotSentence(
            operator,
            slotted_sentence(graph, variant.tree, SlotPhrase(slot.column, operator)),
        )
        for operator in slot.operators
    ]
