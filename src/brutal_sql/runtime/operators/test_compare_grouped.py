"""Tests for compare_overall on a grouped COUNT / AGG (ANT-124), hand-built graph."""

import dataclasses
from types import MappingProxyType

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.runtime import read_hints
from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators import CompareOverallOperator, extreme_hint
from brutal_sql.runtime.operators.compare_columns import CompareRequest
from brutal_sql.runtime.operators.compare_grouped import (
    asks_each_group,
    can_compare_grouped,
    choose_grouped_item,
    extreme_condition,
    requested_aggregate,
)
from brutal_sql.runtime.operators.compare_overall import read_compare_request
from brutal_sql.runtime.operators.select_items import output_items
from brutal_sql.runtime.operators.test_ratio import (
    COUNT,
    COUNT_BY_COUNTRY,
    SUM_BY_COUNTRY,
    aggregation,
    shop_graph,
)
from brutal_sql.runtime.test_operator import MORE_THAN

GRAPH = shop_graph()
OPERATOR = CompareOverallOperator(GRAPH)
CUSTOMER_FROM = 'FROM "shop"."customer" AS "customer"'
LEFT_ORDERS = (
    'LEFT JOIN "shop"."orders" AS "orders" ON "orders"."customer_id" = '
    '"customer"."id"'
)
JOIN_ITEMS = (
    'JOIN "shop"."order_items" AS "order_items" ON '
    '"order_items"."order_id" = "orders"."id"'
)
GROUP = 'GROUP BY "customer"."country"'
LEFT_COUNT = aggregation(
    f'SELECT "customer"."country", {COUNT} AS "count_orders"\n{CUSTOMER_FROM}\n'
    f"{LEFT_ORDERS}\n{GROUP}",
    ("customer.country", "count_orders"),
    "customer, with orders placed if any, number of orders, by country.",
)
MOST = "the country with the most orders"
FEWEST = "the country with the fewest orders"


def extreme_parameters(question: str) -> dict[str, object]:
    """Return the "= MAX" / "= MIN" compare_overall hint of the question."""
    order = next(h for h in read_hints(question) if h.operator == "order_limit")
    return {"hint": extreme_hint(order), "question": question}


def column_hint(function: str, column: str) -> dict[str, object]:
    """Return a compare_overall hint with an explicit column."""
    words = (MatchedWords("the most", 12, 20),)
    parameters = MappingProxyType({"function": function, "column": column})
    return {"hint": Hint("compare_overall", parameters, words, "test")}


def with_sql(candidate: Candidate, sql: str, **changes: object) -> Candidate:
    """Return candidate with another SQL template (and other changes)."""
    return dataclasses.replace(candidate, sql_template=sql, **changes)


def test_the_most_orders_compares_the_count_with_its_maximum() -> None:
    compared, values = OPERATOR.apply_with_values(LEFT_COUNT, extreme_parameters(MOST))
    inner = " ".join(LEFT_COUNT.sql_template.split("\n"))
    assert compared.sql_template.split("\n") == [
        *LEFT_COUNT.sql_template.split("\n"),
        f'HAVING {COUNT} = (SELECT MAX("extreme"."count_orders") FROM ({inner}) '
        'AS "extreme")',
    ]
    assert compared.output_columns == LEFT_COUNT.output_columns
    assert compared.candidate_id.endswith("+compare_overall")
    assert compared.sentence.endswith("with the highest number of orders.")
    assert values == {} and compared.value_slots == ()


def test_the_fewest_orders_uses_min_on_a_left_joined_count() -> None:
    compared = OPERATOR.apply(LEFT_COUNT, extreme_parameters(FEWEST))
    assert compared.sql_template.split("\n")[-1].startswith(
        f'HAVING {COUNT} = (SELECT MIN("extreme"."count_orders") FROM (SELECT '
    )
    assert compared.sentence.endswith("with the lowest number of orders.")


def test_a_count_does_not_apply_where_groups_with_no_rows_are_lost() -> None:
    assert not OPERATOR.applies_to(COUNT_BY_COUNTRY, extreme_parameters(MOST))
    assert not OPERATOR.applies_to(COUNT_BY_COUNTRY, extreme_parameters(FEWEST))
    filtered = with_sql(
        LEFT_COUNT,
        LEFT_COUNT.sql_template.replace(GROUP, f'WHERE "customer"."id" > 1\n{GROUP}'),
    )
    assert not OPERATOR.applies_to(filtered, extreme_parameters(FEWEST))
    assert not OPERATOR.applies_to(filtered, extreme_parameters(MOST))


def test_min_over_a_sum_compares_the_groups_that_have_rows() -> None:
    question = "the country with the lowest total amount"
    compared = OPERATOR.apply(SUM_BY_COUNTRY, extreme_parameters(question))
    assert compared.sql_template.split("\n")[-1].startswith(
        'HAVING SUM("orders"."total_amount") = (SELECT MIN("extreme"."agg1") '
    )


def test_a_sum_over_repeated_rows_is_refused_but_max_is_not() -> None:
    question = "the country with the highest total amount"
    fanned = with_sql(
        SUM_BY_COUNTRY,
        SUM_BY_COUNTRY.sql_template.replace(GROUP, f"{JOIN_ITEMS}\n{GROUP}"),
    )
    assert OPERATOR.applies_to(SUM_BY_COUNTRY, extreme_parameters(question))
    assert not OPERATOR.applies_to(fanned, extreme_parameters(question))
    maximum = with_sql(fanned, fanned.sql_template.replace("SUM(", "MAX("))
    assert OPERATOR.applies_to(maximum, extreme_parameters(question))


@pytest.mark.parametrize(
    "tail",
    [
        '\nORDER BY "customer"."country"',
        f"\nORDER BY {COUNT} DESC NULLS LAST\nFETCH FIRST 1 ROWS WITH TIES",
        "\nLIMIT 1",
    ],
)
def test_a_candidate_that_already_sorts_or_cuts_is_refused(tail: str) -> None:
    ordered = with_sql(LEFT_COUNT, LEFT_COUNT.sql_template + tail)
    assert not can_compare_grouped(ordered)
    assert not OPERATOR.applies_to(ordered, extreme_parameters(MOST))


def test_open_slots_are_refused() -> None:
    open_agg = with_sql(
        SUM_BY_COUNTRY,
        SUM_BY_COUNTRY.sql_template.replace("SUM(", "{agg1}("),
        slots=("agg1",),
    )
    assert not OPERATOR.applies_to(
        open_agg, extreme_parameters("the country with the highest total amount")
    )
    bound = with_sql(
        LEFT_COUNT,
        LEFT_COUNT.sql_template + f"\nHAVING {COUNT} {{op1}} {{value1}}",
        slots=("value1",),
        value_slots=MORE_THAN.value_slots,
    )
    assert not can_compare_grouped(bound)
    assert not OPERATOR.applies_to(bound, extreme_parameters(MOST))


def test_a_window_or_no_group_by_is_refused() -> None:
    windowed = with_sql(
        LEFT_COUNT,
        LEFT_COUNT.sql_template.replace(
            ' AS "count_orders"', ' AS "count_orders", SUM(1) OVER () AS "w"', 1
        ),
        output_columns=(*LEFT_COUNT.output_columns, "w"),
    )
    single = aggregation(
        f'SELECT {COUNT} AS "count_orders"\nFROM "shop"."orders" AS "orders"',
        ("count_orders",),
        "orders, number of orders.",
    )
    for candidate in (windowed, single):
        assert not can_compare_grouped(candidate)
        assert not OPERATOR.applies_to(candidate, extreme_parameters(MOST))


@pytest.mark.parametrize(
    "question",
    [
        "the country with the most",
        "the country with the most complaints",
        "the country with the most quantity",
    ],
)
def test_no_named_count_or_aggregate_is_not_a_guess(question: str) -> None:
    assert not OPERATOR.applies_to(LEFT_COUNT, extreme_parameters(question))


def test_an_average_of_a_grouped_output_is_refused() -> None:
    question = "countries with number of orders above average"
    hint = next(h for h in read_hints(question) if h.operator == "compare_overall")
    parameters = {"hint": hint, "question": question}
    assert not OPERATOR.applies_to(COUNT_BY_COUNTRY, parameters)
    assert not OPERATOR.applies_to(LEFT_COUNT, column_hint("AVG", "count_orders"))


@pytest.mark.parametrize(
    "question",
    [
        "the country with the earliest orders",
        "the country with the most orders per customer",
    ],
)
def test_date_wording_or_per_group_is_refused(question: str) -> None:
    assert not OPERATOR.applies_to(LEFT_COUNT, extreme_parameters(question))


def test_the_hint_column_must_be_an_aggregate_output() -> None:
    assert OPERATOR.applies_to(LEFT_COUNT, column_hint("MAX", "count_orders"))
    assert not OPERATOR.applies_to(LEFT_COUNT, column_hint("MAX", "customer.country"))
    assert not OPERATOR.applies_to(LEFT_COUNT, column_hint("MAX", "agg9"))


def test_extreme_condition_refuses_bad_input() -> None:
    items = {item.name: item for item in output_items(GRAPH, LEFT_COUNT)}
    sql = LEFT_COUNT.sql_template
    assert extreme_condition(sql, items["count_orders"], "MIN").startswith(
        f'{COUNT} = (SELECT MIN("extreme"."count_orders") FROM (SELECT '
    )
    with pytest.raises(OperatorError, match="function"):
        extreme_condition(sql, items["count_orders"], "AVG")
    with pytest.raises(OperatorError, match="COUNT or AGG"):
        extreme_condition(sql, items["customer.country"], "MAX")
    with pytest.raises(OperatorError, match="plain SELECT"):
        extreme_condition(f"WITH t AS (SELECT 1)\n{sql}", items["count_orders"], "MAX")


def test_rewrite_refuses_a_candidate_it_does_not_apply_to() -> None:
    with pytest.raises(OperatorError, match="does not apply"):
        OPERATOR.rewrite(COUNT_BY_COUNTRY, extreme_parameters(MOST))


def request_of(question: str) -> CompareRequest:
    """Return the checked compare_overall request of the question."""
    request = read_compare_request(extreme_parameters(question))
    assert request is not None
    return request


def test_can_compare_grouped_accepts_a_plain_grouped_count() -> None:
    assert can_compare_grouped(COUNT_BY_COUNTRY) and can_compare_grouped(LEFT_COUNT)
    plain = with_sql(SUM_BY_COUNTRY, SUM_BY_COUNTRY.sql_template, shape_id="")
    assert not can_compare_grouped(plain)


def test_asks_each_group_reads_date_wording_and_per_phrases() -> None:
    assert not asks_each_group(request_of(MOST))
    assert asks_each_group(request_of("the country with the earliest orders"))
    assert asks_each_group(request_of(f"{MOST} per customer"))


def test_requested_aggregate_is_the_named_count_or_none() -> None:
    found = requested_aggregate(GRAPH, LEFT_COUNT, request_of(MOST))
    assert found is not None and found.name == "count_orders"
    unnamed = request_of("the country with the most")
    assert requested_aggregate(GRAPH, LEFT_COUNT, unnamed) is None


def test_choose_grouped_item_refuses_average_and_plain_candidates() -> None:
    request = request_of(MOST)
    assert choose_grouped_item(GRAPH, LEFT_COUNT, request) is not None
    average = dataclasses.replace(request, function="AVG", comparison=">")
    assert choose_grouped_item(GRAPH, LEFT_COUNT, average) is None
    plain = with_sql(LEFT_COUNT, LEFT_COUNT.sql_template, shape_id="")
    assert choose_grouped_item(GRAPH, plain, request) is None
