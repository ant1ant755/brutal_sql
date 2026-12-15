"""Tests for the runtime operator interface (ANT-92)."""

import copy
import dataclasses
from types import MappingProxyType

import pytest

from brutal_sql.candidates import Candidate, CandidateError
from brutal_sql.candidates.test_model import AGGREGATION, PLAIN
from brutal_sql.graph import TableColumn, ValueSlot
from brutal_sql.runtime import (
    IdentityOperator,
    Operator,
    OperatorError,
    OperatorParameters,
    Rewrite,
    extend_sentence,
    require_operator_name,
)

MORE_THAN_KEY = "customer+orders_by_customer[semi]"
MORE_THAN = Candidate(
    candidate_id=f"{MORE_THAN_KEY}/v0/r:customer/value1",
    sentence="customer with number of orders greater than ___.",
    sql_template='SELECT "customer"."id"\nFROM "shop"."customer" AS "customer"\n'
    'WHERE "orders_by_customer"."count_orders" {op1} {value1}',
    slots=("value1",),
    tree_key=MORE_THAN_KEY,
    shape_id="",
    output_columns=("customer.id",),
    value_slots=(
        ValueSlot(
            "value1",
            TableColumn("orders_by_customer", "count_orders"),
            operators=(">",),
        ),
    ),
)
"""A value-slot candidate, built by hand so these tests need no graph."""


class LimitOperator(Operator):
    """A test operator: adds LIMIT {parameters['n']} and a phrase."""

    name = "limit"

    def applies_to(self, candidate: Candidate, parameters: OperatorParameters) -> bool:
        """Return True for candidates without AGG slots, when n is a number."""
        return not candidate.is_aggregation and isinstance(parameters.get("n"), int)

    def rewrite(self, candidate: Candidate, parameters: OperatorParameters) -> Rewrite:
        """Return the candidate's SQL with a LIMIT and the phrase "first N"."""
        number = parameters["n"]
        return Rewrite(
            sql_template=f"{candidate.sql_template}\nLIMIT {number}",
            slots=candidate.slots,
            value_slots=candidate.value_slots,
            phrase=f"first {number}",
        )


class BrokenOperator(Operator):
    """A test operator whose rewrite drops the value slots the SQL still has."""

    name = "broken"

    def applies_to(self, candidate: Candidate, parameters: OperatorParameters) -> bool:
        """Return True for every candidate."""
        return True

    def rewrite(self, candidate: Candidate, parameters: OperatorParameters) -> Rewrite:
        """Return the same SQL with no slots (invalid for a value-slot candidate)."""
        return Rewrite(candidate.sql_template, (), (), "broken")


class NotARewriteOperator(BrokenOperator):
    """A test operator whose rewrite returns the wrong type."""

    name = "not_a_rewrite"

    def rewrite(self, candidate: Candidate, parameters: OperatorParameters) -> Rewrite:
        """Return a string instead of a Rewrite."""
        return "SELECT 1"  # type: ignore[return-value]


def test_operator_adds_its_name_to_the_id_and_its_phrase_to_the_sentence() -> None:
    result = LimitOperator().apply(PLAIN, {"n": 3})
    assert result.candidate_id == f"{PLAIN.candidate_id}+limit"
    assert result.sentence == "customer placed orders, first 3."
    assert result.sql_template.endswith("\nLIMIT 3")
    assert (result.tree_key, result.output_columns) == (
        PLAIN.tree_key,
        PLAIN.output_columns,
    )


def test_operators_chain_their_names_in_the_id() -> None:
    once = LimitOperator().apply(PLAIN, {"n": 3})
    twice = IdentityOperator().apply(once, {})
    assert twice.candidate_id == f"{PLAIN.candidate_id}+limit+identity"


def test_rewrite_can_replace_the_output_columns() -> None:
    class RenameOperator(IdentityOperator):
        name = "rename"

        def rewrite(
            self, candidate: Candidate, parameters: OperatorParameters
        ) -> Rewrite:
            base = super().rewrite(candidate, parameters)
            return dataclasses.replace(base, output_columns=("customer.name",))

    result = RenameOperator().apply(PLAIN, {})
    assert result.output_columns == ("customer.name",)


def test_input_candidate_is_unchanged_after_an_operator_runs() -> None:
    for candidate, operator, parameters in (
        (MORE_THAN, LimitOperator(), {"n": 5}),
        (MORE_THAN, IdentityOperator(), {"n": 5}),
        (AGGREGATION, IdentityOperator(), {}),
    ):
        snapshot, parameters_before = copy.deepcopy(candidate), dict(parameters)
        result = operator.apply(candidate, parameters)
        assert candidate == snapshot and result is not candidate
        assert parameters == parameters_before


def test_operator_takes_a_read_only_mapping() -> None:
    result = LimitOperator().apply(PLAIN, MappingProxyType({"n": 2}))
    assert result.sentence == "customer placed orders, first 2."


def test_apply_raises_when_the_operator_does_not_apply() -> None:
    with pytest.raises(OperatorError, match="does not apply"):
        LimitOperator().apply(AGGREGATION, {"n": 3})


@pytest.mark.parametrize("parameters", [{}, {"n": "three"}])
def test_applies_to_sees_the_parameters(parameters: dict) -> None:
    assert not LimitOperator().applies_to(PLAIN, parameters)
    with pytest.raises(OperatorError, match="does not apply"):
        LimitOperator().apply(PLAIN, parameters)


def test_invalid_rewrite_raises_an_operator_error() -> None:
    with pytest.raises(OperatorError, match="invalid candidate") as caught:
        BrokenOperator().apply(MORE_THAN, {})
    assert isinstance(caught.value.__cause__, CandidateError)


def test_rewrite_of_the_wrong_type_raises() -> None:
    with pytest.raises(OperatorError, match="must return a Rewrite"):
        NotARewriteOperator().apply(PLAIN, {})


@pytest.mark.parametrize("candidate", [None, "a candidate", PLAIN.__dict__])
def test_apply_rejects_a_non_candidate(candidate: object) -> None:
    with pytest.raises(OperatorError, match="expected a Candidate"):
        IdentityOperator().apply(candidate, {})  # type: ignore[arg-type]


@pytest.mark.parametrize("parameters", [None, [("n", 3)], "n=3"])
def test_apply_rejects_parameters_that_are_not_a_mapping(parameters: object) -> None:
    with pytest.raises(OperatorError, match="mapping"):
        IdentityOperator().apply(PLAIN, parameters)  # type: ignore[arg-type]


def test_operator_error_is_a_candidate_error() -> None:
    assert issubclass(OperatorError, CandidateError)


def test_operator_without_its_methods_cannot_be_made() -> None:
    class Unfinished(Operator):
        name = "unfinished"

    with pytest.raises(TypeError):
        Unfinished()  # type: ignore[abstract]


@pytest.mark.parametrize(
    ("sentence", "phrase", "expected"),
    [
        ("customer placed orders.", "first 3", "customer placed orders, first 3."),
        ("customer placed orders", "first 3", "customer placed orders, first 3."),
        ("customer placed orders. ", " first 3 ", "customer placed orders, first 3."),
        ("customer placed orders.", "", "customer placed orders."),
        ("customer placed orders.", "   ", "customer placed orders."),
    ],
)
def test_extend_sentence(sentence: str, phrase: str, expected: str) -> None:
    assert extend_sentence(sentence, phrase) == expected


@pytest.mark.parametrize("phrase", [None, 3, ("first 3",)])
def test_extend_sentence_rejects_a_phrase_that_is_not_text(phrase: object) -> None:
    with pytest.raises(OperatorError, match="phrase"):
        extend_sentence("customer placed orders.", phrase)  # type: ignore[arg-type]


@pytest.mark.parametrize("name", ["", "Limit", "top-n", "a+b", None])
def test_apply_rejects_an_operator_with_a_bad_name(name: object) -> None:
    operator = IdentityOperator()
    operator.name = name  # type: ignore[assignment]
    with pytest.raises(OperatorError, match="operator name"):
        operator.apply(PLAIN, {})


@pytest.mark.parametrize("name", ["identity", "order_by", "top_n2"])
def test_require_operator_name_accepts_lowercase_words(name: str) -> None:
    require_operator_name(name)


def test_empty_output_columns_from_a_rewrite_raise() -> None:
    class EmptyColumnsOperator(IdentityOperator):
        name = "empty_columns"

        def rewrite(
            self, candidate: Candidate, parameters: OperatorParameters
        ) -> Rewrite:
            base = super().rewrite(candidate, parameters)
            return dataclasses.replace(base, output_columns=())

    with pytest.raises(OperatorError, match="output_columns"):
        EmptyColumnsOperator().apply(PLAIN, {})


class RewordOperator(IdentityOperator):
    """A test operator that rewords the sentence and makes tagged versions."""

    name = "agg_fill"

    def rewrite(self, candidate: Candidate, parameters: OperatorParameters) -> Rewrite:
        """Return the same SQL with the given sentence, phrase and variant."""
        return dataclasses.replace(
            super().rewrite(candidate, parameters),
            sentence=parameters.get("sentence"),
            phrase=str(parameters.get("phrase", "")),
            variant=str(parameters.get("variant", "")),
        )


def test_rewrite_sentence_replaces_the_old_sentence() -> None:
    parameters = {"sentence": "average of total amount, by country.", "phrase": "x"}
    result = RewordOperator().apply(AGGREGATION, parameters)
    assert result.sentence == "average of total amount, by country, x."


def test_rewrite_without_a_sentence_keeps_the_old_one() -> None:
    assert RewordOperator().apply(PLAIN, {}).sentence == PLAIN.sentence


@pytest.mark.parametrize("sentence", ["", "   ", 7])
def test_blank_rewrite_sentence_raises(sentence: object) -> None:
    with pytest.raises(OperatorError, match="sentence"):
        Rewrite(PLAIN.sql_template, (), (), "", sentence=sentence)  # type: ignore


def test_variants_give_each_version_a_unique_id() -> None:
    versions = [
        RewordOperator().apply(AGGREGATION, {"variant": tag})
        for tag in ("sum", "avg", "max", "min")
    ]
    ids = [version.candidate_id for version in versions]
    assert ids[1] == f"{AGGREGATION.candidate_id}+agg_fill:avg"
    assert len(set(ids)) == 4


@pytest.mark.parametrize("variant", ["AVG", "a+b", "a:b", "top n", 3])
def test_bad_variant_raises(variant: object) -> None:
    with pytest.raises(OperatorError, match="variant"):
        Rewrite(PLAIN.sql_template, (), (), "", variant=variant)  # type: ignore
