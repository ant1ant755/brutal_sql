"""Tests for the top-N-per-group operator (ANT-99), on a hand-built graph."""

from types import MappingProxyType

import pytest

from brutal_sql.candidates import Candidate, fill_candidate
from brutal_sql.runtime import OperatorRegistry, read_hints
from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators import TopNPerGroupOperator, WhereOperator
from brutal_sql.runtime.operators.test_where import (
    COUNT_BY_CUSTOMER,
    orders_candidate,
    shop_graph,
    where_parameters,
)

OPERATOR = TopNPerGroupOperator(shop_graph())
ORDERS = orders_candidate("id", "customer_id", "ordered_at", "total_amount")


def group_parameters(question: str) -> dict[str, object]:
    """Return the top_n_per_group hint of the question, with the question."""
    hint = next(h for h in read_hints(question) if h.operator == "top_n_per_group")
    return {"hint": hint, "question": question}


def make_hint(**parameters: object) -> Hint:
    """Return a top_n_per_group hint with the given parameters."""
    words = (MatchedWords("latest 2", 0, 8), MatchedWords("per customer", 16, 28))
    return Hint("top_n_per_group", MappingProxyType(parameters), words, "test")


def test_latest_2_orders_per_customer_ranks_within_each_customer() -> None:
    ranked = OPERATOR.apply(ORDERS, group_parameters("latest 2 orders per customer"))
    assert ranked.sql_template.split("\n") == [
        "SELECT * FROM (",
        'SELECT "orders"."id", "orders"."customer_id", "orders"."ordered_at", '
        '"orders"."total_amount", ROW_NUMBER() OVER (PARTITION BY '
        '"orders"."customer_id" ORDER BY "orders"."ordered_at" DESC NULLS LAST, '
        '"orders"."id" ASC) AS "rn"',
        'FROM "shop"."orders" AS "orders"',
        ') AS "ranked"',
        'WHERE "ranked"."rn" {op1} {value1}',
    ]
    assert ranked.candidate_id == f"{ORDERS.candidate_id}+top_n_per_group"
    assert ranked.sentence == "orders, with total amount, latest 2 per customer."
    assert ranked.output_columns == ORDERS.output_columns + ("rn",)


def test_n_is_a_bound_parameter() -> None:
    parameters = group_parameters("latest 3 orders per customer")
    ranked, values = OPERATOR.apply_with_values(ORDERS, parameters)
    assert ranked.slots == ("value1",)
    assert ranked.value_slots[0].operators == ("<=",)
    assert values == {"value1": 3}
    assert "3" not in ranked.sql_template
    filled = fill_candidate(ranked, values=values)
    assert filled.sql.endswith('WHERE "ranked"."rn" <= %(value1)s')
    assert filled.parameters == {"value1": 3}


def test_ties_wording_uses_rank_and_says_so() -> None:
    question = "latest 2 orders per customer including ties"
    ranked = OPERATOR.apply(ORDERS, group_parameters(question))
    assert 'RANK() OVER (PARTITION BY "orders"."customer_id"' in ranked.sql_template
    assert "ROW_NUMBER" not in ranked.sql_template
    assert ranked.sentence.endswith("latest 2 per customer including ties.")


def test_earliest_sorts_ascending() -> None:
    ranked = OPERATOR.apply(ORDERS, group_parameters("first 2 orders per customer"))
    assert '"orders"."ordered_at" ASC NULLS LAST' in ranked.sql_template
    assert ranked.sentence.endswith("earliest 2 per customer.")


def test_top_n_by_a_named_measure_per_group() -> None:
    question = "top 2 orders by total amount for each customer"
    ranked = OPERATOR.apply(ORDERS, group_parameters(question))
    assert 'ORDER BY "orders"."total_amount" DESC NULLS LAST' in ranked.sql_template
    assert ranked.sentence.endswith("top 2 by total amount per customer.")


def test_missing_n_keeps_one_row_per_group() -> None:
    hint = make_hint(direction="DESC", partition="customers")
    ranked, values = OPERATOR.apply_with_values(
        ORDERS, {"hint": hint, "question": "latest 2 orders per customer"}
    )
    assert values == {"value1": 1}
    assert ranked.sentence.endswith("latest 1 per customer.")


def test_rank_slot_follows_a_where_filter() -> None:
    question = "latest 2 orders with total amount more than 100 per customer"
    filtered = WhereOperator(shop_graph()).apply(ORDERS, where_parameters(question))
    ranked, values = OPERATOR.apply_with_values(filtered, group_parameters(question))
    assert ranked.slots == ("value1", "value2")
    assert values == {"value2": 2}
    assert ranked.sql_template.endswith('WHERE "ranked"."rn" {op2} {value2}')
    filled = fill_candidate(ranked, values={"value1": 100, **values})
    assert filled.parameters == {"value1": 100, "value2": 2}
    assert '"orders"."total_amount" > %(value1)s' in filled.sql


COUNT_BY_CUSTOMER_AND_STATUS = Candidate(
    candidate_id="orders[]/g5/r:orders",
    sentence="orders, number of orders, by customer id and status.",
    sql_template='SELECT "orders"."customer_id", "orders"."status", COUNT(DISTINCT '
    '"orders"."id") AS "count_orders"\nFROM "shop"."orders" AS "orders"\n'
    'GROUP BY "orders"."customer_id", "orders"."status"',
    slots=(),
    tree_key="orders[]",
    shape_id="orders[]/g5",
    output_columns=("orders.customer_id", "orders.status", "count_orders"),
)


def test_aggregation_ranks_groups_of_a_wider_group_by() -> None:
    question = "top 2 statuses by number of orders per customer"
    parameters = group_parameters(question)
    ranked = OPERATOR.apply(COUNT_BY_CUSTOMER_AND_STATUS, parameters)
    assert 'PARTITION BY "orders"."customer_id" ORDER BY COUNT(DISTINCT' in (
        ranked.sql_template
    )
    assert ranked.sentence.endswith("top 2 by number of orders per customer.")


def test_aggregation_grouped_by_the_partition_alone_does_not_apply() -> None:
    question = "top 2 customers by number of orders per customer"
    parameters = group_parameters(question)
    assert not OPERATOR.applies_to(COUNT_BY_CUSTOMER, parameters)
    with pytest.raises(OperatorError, match="does not apply"):
        OPERATOR.apply(COUNT_BY_CUSTOMER, parameters)


def test_registry_runs_the_operator_by_hint_name() -> None:
    registry = OperatorRegistry()
    registry.register(OPERATOR)
    parameters = group_parameters("latest 2 orders per customer")
    name = parameters["hint"].operator
    ranked, values = registry.apply_with_values_if_applicable(name, ORDERS, parameters)
    assert ranked.candidate_id == f"{ORDERS.candidate_id}+top_n_per_group"
    assert values == {"value1": 2}
    assert registry.applicable(ORDERS, parameters) == (OPERATOR,)


def test_the_input_candidate_is_not_changed() -> None:
    before = Candidate(**vars(ORDERS))
    OPERATOR.apply(ORDERS, group_parameters("latest 2 orders per customer"))
    assert ORDERS == before
