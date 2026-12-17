"""Negative tests for the ratio operator (ANT-102): where it must not apply."""

import dataclasses
from types import MappingProxyType

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators import RatioOperator
from brutal_sql.runtime.operators.test_ratio import (
    COUNT,
    COUNT_BY_COUNTRY,
    LEFT_COMPLAINTS,
    OPERATOR,
    ORDERS_FROM,
    ORDERS_WITH_COMPLAINTS,
    SUM,
    SUM_BY_COUNTRY,
    aggregation,
    make_hint,
    ratio_parameters,
    shop_graph,
)

PART = "percentage of orders that got a complaint"
SHARE = "share of total amount by country"


def edited(candidate: Candidate, old: str, new: str) -> Candidate:
    """Return candidate with old replaced by new in its SQL."""
    return dataclasses.replace(
        candidate, sql_template=candidate.sql_template.replace(old, new)
    )


def with_line(candidate: Candidate, line: str) -> Candidate:
    """Return candidate with line added to the end of its SQL."""
    return dataclasses.replace(
        candidate, sql_template=f"{candidate.sql_template}\n{line}"
    )


def test_bad_operator_input_raises() -> None:
    with pytest.raises(OperatorError):
        RatioOperator("graph")  # type: ignore[arg-type]
    with pytest.raises(OperatorError):
        OPERATOR.applies_to("candidate", {})  # type: ignore[arg-type]
    with pytest.raises(OperatorError):
        OPERATOR.applies_to(SUM_BY_COUNTRY, ["hint"])  # type: ignore[arg-type]
    where = Hint("where", MappingProxyType({}), (), "test")
    for hint in (where, "share"):
        with pytest.raises(OperatorError):
            OPERATOR.applies_to(SUM_BY_COUNTRY, {"hint": hint, "question": SHARE})


def test_rewrite_raises_when_it_does_not_apply() -> None:
    with pytest.raises(OperatorError):
        OPERATOR.rewrite(SUM_BY_COUNTRY, {"question": SHARE})
    with pytest.raises(OperatorError):
        OPERATOR.apply(SUM_BY_COUNTRY, ratio_parameters(PART))


@pytest.mark.parametrize(
    "parameters",
    [
        {},
        {"question": SHARE},
        {"hint": make_hint(True)},
        {"hint": make_hint(True), "question": None},
        {"hint": make_hint(True), "question": 42},
        {"hint": make_hint("yes"), "question": SHARE},
        {"hint": make_hint(None), "question": SHARE},
        {"hint": Hint("ratio", {"percent": True}, ("x",), "t"), "question": SHARE},
    ],
)
def test_bad_question_input_does_not_apply(parameters: dict) -> None:
    assert not OPERATOR.applies_to(SUM_BY_COUNTRY, parameters)


def test_plain_rows_get_no_ratio() -> None:
    plain = dataclasses.replace(
        SUM_BY_COUNTRY,
        shape_id="",
        sql_template=f'SELECT "orders"."id", "orders"."total_amount"\n{ORDERS_FROM}',
        output_columns=("orders.id", "orders.total_amount"),
    )
    assert not OPERATOR.applies_to(plain, ratio_parameters(SHARE))


@pytest.mark.parametrize(
    ("candidate", "question"),
    [(ORDERS_WITH_COMPLAINTS, PART), (SUM_BY_COUNTRY, SHARE)],
)
@pytest.mark.parametrize(
    "line",
    [
        'WHERE "orders"."total_amount" > 5',
        "WHERE EXISTS (SELECT 1)",
        'HAVING COUNT(DISTINCT "orders"."id") > 1',
        'ORDER BY "agg1" DESC NULLS LAST',
        "FETCH FIRST 1 ROWS WITH TIES",
    ],
)
def test_filtered_or_ordered_candidates_get_no_ratio(
    candidate: Candidate, question: str, line: str
) -> None:
    assert OPERATOR.applies_to(candidate, ratio_parameters(question))
    changed = with_line(candidate, line)
    assert not OPERATOR.applies_to(changed, ratio_parameters(question))


def test_an_open_agg_slot_or_another_function_gets_no_share() -> None:
    open_slot = dataclasses.replace(
        SUM_BY_COUNTRY,
        sql_template=SUM_BY_COUNTRY.sql_template.replace("SUM(", "{agg1}("),
        slots=("agg1",),
    )
    parameters = ratio_parameters(SHARE)
    assert not OPERATOR.applies_to(open_slot, parameters)
    for function in ("AVG", "MIN", "MAX"):
        filled = edited(SUM_BY_COUNTRY, "SUM(", f"{function}(")
        assert not OPERATOR.applies_to(filled, parameters), function


def test_an_inner_join_has_no_part_of_a_whole() -> None:
    inner = edited(ORDERS_WITH_COMPLAINTS, "LEFT JOIN", "JOIN")
    assert not OPERATOR.applies_to(inner, ratio_parameters(PART))
    alone = edited(ORDERS_WITH_COMPLAINTS, f"\n{LEFT_COMPLAINTS}", "")
    assert not OPERATOR.applies_to(alone, ratio_parameters(PART))


@pytest.mark.parametrize(
    "question",
    [
        "percentage of complaints with an order",
        "percentage of orders",
        "percentage of customers whose orders got a complaint",
        "percentage of orders with a complaint by customer",
        "percentage of orders with a complaint per country",
        "complaints: what share do orders have",
    ],
)
def test_part_of_a_whole_needs_the_whole_then_the_part(question: str) -> None:
    assert not OPERATOR.applies_to(ORDERS_WITH_COMPLAINTS, ratio_parameters(question))


def test_the_count_must_be_of_the_whole_rows() -> None:
    complaints_counted = edited(
        ORDERS_WITH_COMPLAINTS, COUNT, 'COUNT(DISTINCT "complaints"."id")'
    )
    complaints_counted = dataclasses.replace(
        edited(complaints_counted, "count_orders", "count_complaints"),
        output_columns=("count_complaints",),
    )
    parameters = ratio_parameters(PART)
    assert not OPERATOR.applies_to(complaints_counted, parameters)
    not_distinct = edited(ORDERS_WITH_COMPLAINTS, "DISTINCT ", "")
    assert not OPERATOR.applies_to(not_distinct, parameters)
    by_customer = edited(
        ORDERS_WITH_COMPLAINTS, '"orders"."id")', '"orders"."customer_id")'
    )
    assert not OPERATOR.applies_to(by_customer, parameters)


def test_a_part_table_without_a_single_key_gets_no_ratio() -> None:
    graph = shop_graph()
    complaints = next(node for node in graph.nodes if node.name == "complaints")
    complaints.primary_key = ()
    operator = RatioOperator(graph)
    assert not operator.applies_to(ORDERS_WITH_COMPLAINTS, ratio_parameters(PART))


def test_grouped_counts_get_no_part_of_a_whole() -> None:
    grouped = aggregation(
        f'SELECT "orders"."customer_id", {COUNT} AS "count_orders"\n'
        f'{ORDERS_FROM}\n{LEFT_COMPLAINTS}\nGROUP BY "orders"."customer_id"',
        ("orders.customer_id", "count_orders"),
        "orders, number of orders, by customer id.",
    )
    assert not OPERATOR.applies_to(grouped, ratio_parameters(PART))


@pytest.mark.parametrize(
    "question",
    [
        "share of total amount",
        "share of total amount of each order",
        "share of quantity by country",
        "share of total amount of the country",
        "share of total amount of complaints by country",
    ],
)
def test_a_share_needs_the_named_measure_and_group(question: str) -> None:
    assert not OPERATOR.applies_to(SUM_BY_COUNTRY, ratio_parameters(question))


def test_a_share_needs_exactly_one_group_and_one_aggregate() -> None:
    ungrouped = aggregation(
        f'SELECT {SUM} AS "agg1"\n{ORDERS_FROM}', ("agg1",), "orders."
    )
    parameters = ratio_parameters(SHARE)
    assert not OPERATOR.applies_to(ungrouped, parameters)
    two_groups = edited(
        SUM_BY_COUNTRY,
        'GROUP BY "customer"."country"',
        'GROUP BY "customer"."country", "customer"."id"',
    )
    assert not OPERATOR.applies_to(two_groups, parameters)


def fanned_out(join: str = "JOIN") -> Candidate:
    """Return SUM(total_amount) by country, joined to order_items (to-many)."""
    join_items = (
        f'{join} "shop"."order_items" AS "order_items" ON '
        '"order_items"."order_id" = "orders"."id"'
    )
    return edited(SUM_BY_COUNTRY, "\nGROUP BY", f"\n{join_items}\nGROUP BY")


def test_a_sum_whose_join_repeats_rows_gets_no_share() -> None:
    for join in ("JOIN", "LEFT JOIN"):
        candidate = fanned_out(join)
        assert not OPERATOR.applies_to(candidate, ratio_parameters(SHARE)), join
    counted = dataclasses.replace(
        edited(
            fanned_out("LEFT JOIN"), f'{SUM} AS "agg1"', f'{COUNT} AS "count_orders"'
        ),
        output_columns=COUNT_BY_COUNTRY.output_columns,
    )
    question = ratio_parameters("share of orders by country")
    assert OPERATOR.applies_to(counted, question), "a distinct count is not repeated"


def test_a_group_reached_to_many_gets_no_share() -> None:
    by_item = aggregation(
        f'SELECT "order_items"."quantity", {COUNT} AS "count_orders"\n{ORDERS_FROM}'
        '\nJOIN "shop"."order_items" AS "order_items" ON '
        '"order_items"."order_id" = "orders"."id"\nGROUP BY "order_items"."quantity"',
        ("order_items.quantity", "count_orders"),
        "orders, number of orders, by quantity.",
    )
    question = "share of orders by quantity"
    assert not OPERATOR.applies_to(by_item, ratio_parameters(question))


def test_a_hint_with_no_words_still_needs_named_tables() -> None:
    hint = Hint("ratio", MappingProxyType({"percent": True}), (), "test")
    parameters = {"hint": hint, "question": "orders"}
    assert not OPERATOR.applies_to(ORDERS_WITH_COMPLAINTS, parameters)
    words = (MatchedWords("share", 0, 5),)
    hint = Hint("ratio", MappingProxyType({"percent": True}), words, "test")
    assert not OPERATOR.applies_to(SUM_BY_COUNTRY, {"hint": hint, "question": "x"})
