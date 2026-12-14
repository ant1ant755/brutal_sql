"""Unit tests for fill_candidate: functions, operators and bound values."""

import dataclasses

import pytest

from brutal_sql.candidates import CandidateError, fill_candidate, value_slot_candidates
from brutal_sql.candidates.filling import with_operators
from brutal_sql.candidates.test_model import AGGREGATION, PLAIN
from brutal_sql.graph import JoinType, TableColumn, ValueSlot
from brutal_sql.sentences.test_derived import GRAPH, one_edge_tree
from brutal_sql.sql import FilledQuery, SqlBuildError

SEMI_ORDERS = one_edge_tree(GRAPH, "orders_by_customer", JoinType.SEMI)
MORE_THAN, AT_LEAST = value_slot_candidates(GRAPH, SEMI_ORDERS)[:2]
SLOTTED = value_slot_candidates(
    GRAPH, one_edge_tree(GRAPH, "orders_by_customer__total_amount", JoinType.SEMI)
)[0]
SECRET = "1; DROP TABLE customer -- secret-value"


def test_value_becomes_a_bound_parameter() -> None:
    filled = fill_candidate(MORE_THAN, values={"value1": 3})
    assert '"count_orders" > %(value1)s' in filled.sql
    assert filled.parameters == {"value1": 3}
    assert "{" not in filled.sql


def test_the_operator_is_the_candidates_own() -> None:
    filled = fill_candidate(AT_LEAST, values={"value1": 3})
    assert '"count_orders" >= %(value1)s' in filled.sql


def test_agg_function_and_value_are_both_filled() -> None:
    filled = fill_candidate(SLOTTED, {"agg1": "SUM"}, {"value1": 2.5})
    assert 'SUM("orders"."total_amount")' in filled.sql
    assert filled.parameters == {"value1": 2.5}


def test_plain_candidate_fills_to_its_own_sql() -> None:
    assert fill_candidate(PLAIN) == FilledQuery(PLAIN.sql_template, {})


def test_aggregation_candidate_fills_its_function() -> None:
    filled = fill_candidate(AGGREGATION, {"agg1": "AVG"})
    assert filled.sql.startswith('SELECT "customer"."country", AVG(')


def test_a_value_of_the_wrong_type_never_shows_in_the_error() -> None:
    with pytest.raises(SqlBuildError) as raised:
        fill_candidate(MORE_THAN, values={"value1": SECRET})
    assert "needs a number value" in str(raised.value)
    assert SECRET not in str(raised.value), "the value leaked into the error"


def test_another_operator_is_refused_without_repeating_it() -> None:
    with pytest.raises(SqlBuildError, match="not allowed") as raised:
        fill_candidate(MORE_THAN, values={"value1": 3, "op1": "<"})
    assert "<" not in str(raised.value).split("one of")[0], "operator leaked"


def test_an_unknown_key_is_refused_without_repeating_it() -> None:
    with pytest.raises(SqlBuildError) as raised:
        fill_candidate(MORE_THAN, values={"value1": 3, SECRET: 1})
    assert SECRET not in str(raised.value), "the key leaked into the error"


def test_a_missing_value_raises() -> None:
    with pytest.raises(SqlBuildError, match="no entry for slot"):
        fill_candidate(MORE_THAN)


def test_a_missing_function_raises() -> None:
    with pytest.raises(SqlBuildError, match="no function"):
        fill_candidate(SLOTTED, values={"value1": 1})


def test_a_function_for_a_plain_candidate_raises() -> None:
    with pytest.raises(SqlBuildError, match="has no slot"):
        fill_candidate(PLAIN, {"agg1": "SUM"})


def test_percent_signs_in_the_sql_are_escaped() -> None:
    candidate = dataclasses.replace(
        MORE_THAN, sql_template=MORE_THAN.sql_template.replace("SELECT", "SELECT 5 %")
    )
    assert "5 %%" in fill_candidate(candidate, values={"value1": 1}).sql


@pytest.mark.parametrize("bad", ["customer", 3, None])
def test_not_a_candidate_raises(bad: object) -> None:
    with pytest.raises(CandidateError, match="not a Candidate"):
        fill_candidate(bad)  # type: ignore[arg-type]


@pytest.mark.parametrize("name", ["functions", "values"])
def test_a_non_mapping_raises_without_repeating_it(name: str) -> None:
    with pytest.raises(CandidateError, match=f"{name} must be a mapping") as raised:
        fill_candidate(MORE_THAN, **{name: [SECRET]})
    assert SECRET not in str(raised.value), "the value leaked into the error"


def test_with_operators_adds_only_single_operators() -> None:
    column = TableColumn("t", "c")
    single = ValueSlot("value1", column, operators=(">",))
    several = ValueSlot("value2", column, operators=(">", "<"))
    entries = with_operators((single, several), {"value1": 1, "value2": 2})
    assert entries == {"value1": 1, "value2": 2, "op1": ">"}
