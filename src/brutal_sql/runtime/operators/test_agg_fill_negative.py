"""Negative tests for the AGG fill operator (ANT-97)."""

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.runtime import OperatorError
from brutal_sql.runtime.operators import AggFillOperator
from brutal_sql.runtime.operators.test_agg_fill import (
    AMOUNT_BY_COUNTRY,
    ORDERS_FROM,
    items_candidate,
    shop_graph,
)

PLAIN = Candidate(
    candidate_id="orders[]/v1/r:orders",
    sentence="orders, with total amount.",
    sql_template=f'SELECT "orders"."total_amount"\n{ORDERS_FROM}',
    slots=(),
    tree_key="orders[]",
    shape_id="",
    output_columns=("orders.total_amount",),
)


def operator() -> AggFillOperator:
    return AggFillOperator(shop_graph())


def test_a_candidate_without_agg_slots_does_not_apply() -> None:
    parameters = {"question": "total amount"}
    assert operator().versions(PLAIN, parameters) == ()
    assert operator().applies_to(PLAIN, parameters) is False
    with pytest.raises(OperatorError, match="0 versions"):
        operator().rewrite(PLAIN, parameters)


def test_three_unhinted_slots_do_not_apply() -> None:
    candidate = items_candidate("price", "quantity", "discount")
    parameters = {"question": "items by category"}
    assert operator().versions(candidate, parameters) == ()
    assert operator().apply_all(candidate, parameters) == ()


def test_three_slots_with_one_hinted_give_16_versions() -> None:
    candidate = items_candidate("price", "quantity", "discount")
    versions = operator().versions(candidate, {"question": "average price"})
    assert len(versions) == 16


def test_an_expanded_slot_cannot_be_applied_directly() -> None:
    parameters = {"question": "orders by country"}
    assert operator().applies_to(AMOUNT_BY_COUNTRY, parameters) is False
    with pytest.raises(OperatorError, match="does not apply"):
        operator().apply(AMOUNT_BY_COUNTRY, parameters)
    with pytest.raises(OperatorError, match="4 versions"):
        operator().rewrite(AMOUNT_BY_COUNTRY, parameters)


@pytest.mark.parametrize(
    "functions",
    [{"agg1": "COUNT"}, {"agg1": "SUM(1); DROP TABLE x --"}, {"agg1": "sum"}],
)
def test_explicit_function_outside_the_allowlist_raises(functions: dict) -> None:
    with pytest.raises(OperatorError, match="SUM, AVG, MIN or MAX") as raised:
        operator().apply(AMOUNT_BY_COUNTRY, {"functions": functions})
    assert "DROP" not in str(raised.value)


@pytest.mark.parametrize("functions", [{}, {"agg1": "SUM", "agg2": "SUM"}])
def test_explicit_functions_must_name_exactly_the_slots(functions: dict) -> None:
    with pytest.raises(OperatorError, match="exactly the slots"):
        operator().versions(AMOUNT_BY_COUNTRY, {"functions": functions})


@pytest.mark.parametrize(
    ("parameters", "message"),
    [
        ({"functions": "SUM"}, "'functions' must be a mapping"),
        ({"question": 3}, "'question' must be a string"),
        ({"hints": "average"}, "'hints' must be a sequence"),
        ({"hints": ["average"]}, "Hint objects only"),
    ],
)
def test_wrong_parameter_types_raise(parameters: dict, message: str) -> None:
    with pytest.raises(OperatorError, match=message):
        operator().versions(AMOUNT_BY_COUNTRY, parameters)


def test_graph_must_be_a_graph() -> None:
    with pytest.raises(OperatorError, match="graph must be a Graph"):
        AggFillOperator("shop")


def test_candidate_must_be_a_candidate() -> None:
    with pytest.raises(OperatorError, match="expected a Candidate"):
        operator().versions("orders", {})
