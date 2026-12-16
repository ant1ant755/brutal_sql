"""Tests for the public helpers of the top-N-per-group operator (ANT-99)."""

import dataclasses

import pytest

from brutal_sql.graph import ValueSlotError
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators import group_phrase, rank_slot
from brutal_sql.runtime.operators.ranking_sql import RANK
from brutal_sql.runtime.operators.test_top_n_per_group import (
    OPERATOR,
    ORDERS,
    group_parameters,
    make_hint,
)
from brutal_sql.runtime.operators.test_where import AGG_BY_STATUS
from brutal_sql.runtime.operators.top_n_per_group import (
    can_rank,
    ranked_sql,
    read_group_request,
)


@pytest.mark.parametrize("number", [0, -1])
def test_rank_slot_number_below_1_raises(number: int) -> None:
    with pytest.raises(ValueSlotError):
        rank_slot(number)


def test_read_group_request_reads_the_hint() -> None:
    parameters = group_parameters("latest 3 orders per customers")
    request = read_group_request(parameters)
    assert (request.direction, request.n, request.partition) == (
        "DESC",
        3,
        "customers",
    )
    assert request.question == parameters["question"]


def test_read_group_request_without_usable_input_is_none() -> None:
    assert read_group_request({}) is None
    bad_n = {"hint": make_hint(direction="DESC", n=0, partition="customer")}
    assert read_group_request(bad_n) is None
    with pytest.raises(OperatorError, match="top_n_per_group"):
        read_group_request({"hint": 3})


def test_can_rank_a_plain_select_only() -> None:
    assert can_rank(ORDERS) and can_rank(AGG_BY_STATUS)
    sorted_sql = ORDERS.sql_template + '\nORDER BY "orders"."id" ASC'
    assert not can_rank(dataclasses.replace(ORDERS, sql_template=sorted_sql))


def test_group_phrase_reads_the_ranking() -> None:
    ranking = OPERATOR.choose(ORDERS, group_parameters("latest 3 orders per customer"))
    assert group_phrase(ranking) == "latest 3 per customer"
    with_rank = dataclasses.replace(ranking, function=RANK, direction="ASC")
    assert group_phrase(with_rank) == "earliest 3 per customer including ties"


def test_ranked_sql_uses_the_slot_and_refuses_a_ranked_template() -> None:
    ranking = OPERATOR.choose(ORDERS, group_parameters("latest 3 orders per customer"))
    sql = ranked_sql(ORDERS, ranking, rank_slot(4))
    assert sql.endswith('WHERE "ranked"."rn" {op4} {value4}')
    ranked = dataclasses.replace(
        ORDERS, sql_template=sql, slots=("value4",), value_slots=(rank_slot(4),)
    )
    with pytest.raises(OperatorError, match="plain SELECT"):
        ranked_sql(ranked, ranking, rank_slot(5))
