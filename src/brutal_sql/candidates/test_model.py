"""Tests for the Candidate record (ANT-70): valid records and every rejection."""

import dataclasses

import pytest

from brutal_sql.candidates import Candidate, CandidateError
from brutal_sql.graph import GraphError

TREE_KEY = "customer+orders[orders_customer_id_fkey:inner:]"
PLAIN = Candidate(
    candidate_id=f"{TREE_KEY}/v0/r:customer",
    sentence="customer placed orders.",
    sql_template='SELECT "customer"."id"\nFROM "shop"."customer" AS "customer"',
    slots=(),
    tree_key=TREE_KEY,
    shape_id="",
    output_columns=("customer.id",),
)
AGGREGATION = Candidate(
    candidate_id=f"{TREE_KEY}/g3/r:customer",
    sentence="customer placed orders, aggregate of total amount, by country.",
    sql_template='SELECT "customer"."country", {agg1}("orders"."total_amount") AS '
    '"agg1"\nFROM ...\nGROUP BY "customer"."country"',
    slots=("agg1",),
    tree_key=TREE_KEY,
    shape_id=f"{TREE_KEY}/g3",
    output_columns=("customer.country", "agg1"),
)


def test_plain_candidate_is_valid_and_not_an_aggregation() -> None:
    assert PLAIN.slots == () and not PLAIN.is_aggregation


def test_aggregation_candidate_is_valid_and_is_an_aggregation() -> None:
    assert AGGREGATION.slots == ("agg1",) and AGGREGATION.is_aggregation


def test_candidate_is_frozen() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        PLAIN.sentence = "other."  # type: ignore[misc]


@pytest.mark.parametrize("sentence", ["", "   ", None, 7])
def test_empty_or_missing_sentence_raises(sentence: object) -> None:
    with pytest.raises(CandidateError, match="sentence"):
        dataclasses.replace(PLAIN, sentence=sentence)


@pytest.mark.parametrize("field", ["candidate_id", "sql_template", "tree_key"])
def test_other_empty_text_fields_raise(field: str) -> None:
    with pytest.raises(CandidateError, match=field):
        dataclasses.replace(PLAIN, **{field: " "})


@pytest.mark.parametrize("slot", ["value0", "op1", "agg0", "AGG1", "agg", 1])
def test_unknown_slot_raises(slot: object) -> None:
    with pytest.raises(CandidateError, match="unknown slot"):
        dataclasses.replace(AGGREGATION, slots=(slot,))


def test_slot_missing_from_the_sql_raises() -> None:
    with pytest.raises(CandidateError, match="do not match"):
        dataclasses.replace(AGGREGATION, slots=("agg1", "agg2"))


def test_sql_slot_not_listed_raises() -> None:
    with pytest.raises(CandidateError, match="do not match"):
        dataclasses.replace(AGGREGATION, slots=())


def test_repeated_slot_raises() -> None:
    with pytest.raises(CandidateError, match="repeat"):
        dataclasses.replace(AGGREGATION, slots=("agg1", "agg1"))


def test_slots_must_be_a_tuple() -> None:
    with pytest.raises(CandidateError, match="tuple"):
        dataclasses.replace(AGGREGATION, slots=["agg1"])


def test_plain_candidate_may_hold_a_summary_slot() -> None:
    plain = dataclasses.replace(AGGREGATION, shape_id="")
    assert plain.slots == ("agg1",) and not plain.is_aggregation


def test_value_slot_name_without_its_value_slot_raises() -> None:
    with pytest.raises(CandidateError, match="value slots"):
        dataclasses.replace(PLAIN, slots=("value1",))


@pytest.mark.parametrize("shape_id", ["other+tree[]/g1", TREE_KEY, None])
def test_shape_id_of_another_tree_raises(shape_id: object) -> None:
    with pytest.raises(CandidateError, match="shape_id"):
        dataclasses.replace(AGGREGATION, shape_id=shape_id)


@pytest.mark.parametrize("columns", [(), ["customer.id"], ("customer.id", " ")])
def test_bad_output_columns_raise(columns: object) -> None:
    with pytest.raises(CandidateError, match="output_columns"):
        dataclasses.replace(PLAIN, output_columns=columns)


def test_candidate_error_is_a_graph_error() -> None:
    assert issubclass(CandidateError, GraphError)
