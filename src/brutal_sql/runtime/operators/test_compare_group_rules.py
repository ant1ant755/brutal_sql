"""Tests for when compare_group's form 1 fits (ANT-101)."""

import dataclasses

from brutal_sql.runtime.operators.compare_group import read_group_compare_request
from brutal_sql.runtime.operators.compare_group_rules import (
    choose_group_average,
    has_own_name,
    rows_match_table,
)
from brutal_sql.runtime.operators.select_items import output_items
from brutal_sql.runtime.operators.test_compare_group import (
    ABOVE,
    ORDERS,
    compare_group_parameters,
    make_group_hint,
)
from brutal_sql.runtime.operators.test_compare_overall_negative import LEFT_ORDERS
from brutal_sql.runtime.operators.test_where import orders_candidate, shop_graph

ORDERS_TOTAL = "orders.total_amount"


def test_rows_match_table_on_a_lone_table_but_not_left_joined() -> None:
    orders = orders_candidate("id", "total_amount")
    assert rows_match_table(shop_graph(), orders, "orders") is True
    assert rows_match_table(shop_graph(), LEFT_ORDERS, "orders") is False


def test_rows_match_table_refuses_a_filtered_candidate() -> None:
    filtered = dataclasses.replace(
        ORDERS, sql_template=ORDERS.sql_template + '\nWHERE "orders"."id" > 1'
    )
    assert rows_match_table(shop_graph(), filtered, "orders") is False


def test_has_own_name_refuses_shared_names_and_group_avg() -> None:
    item = output_items(shop_graph(), ORDERS)[2]
    shared = dataclasses.replace(
        ORDERS, output_columns=("orders.id", "customer.total_amount", ORDERS_TOTAL)
    )
    taken = dataclasses.replace(
        ORDERS, output_columns=("orders.id", "x.group_avg", ORDERS_TOTAL)
    )
    assert has_own_name(ORDERS, item) is True
    assert has_own_name(shared, item) is False
    assert has_own_name(taken, item) is False


def test_read_request_gives_form_1_and_form_2() -> None:
    form_1 = read_group_compare_request(compare_group_parameters(ABOVE))
    assert form_1 is not None and (form_1.function, form_1.partition) == (
        "AVG",
        "customer",
    )
    form_2 = read_group_compare_request({"hint": make_group_hint(comparison="<=")})
    assert form_2 is not None and form_2.function is None
    assert form_2.comparison == "<=" and form_2.partition is None


def test_read_request_refuses_unusable_input() -> None:
    assert read_group_compare_request({}) is None
    hint = make_group_hint(comparison=">", partition="customer")
    assert read_group_compare_request({"hint": hint}) is None
    good = compare_group_parameters(ABOVE)["hint"]
    assert read_group_compare_request({"hint": good, "question": 1}) is None


def test_choose_group_average_picks_measure_and_partition() -> None:
    request = read_group_compare_request(compare_group_parameters(ABOVE))
    chosen = choose_group_average(shop_graph(), ORDERS, request)
    assert chosen is not None and chosen.item.name == ORDERS_TOTAL
    assert chosen.partition.item.name == "orders.customer_id"
    assert chosen.comparison == ">"


def test_choose_group_average_refuses_form_2_and_ordered_candidates() -> None:
    form_2 = read_group_compare_request({"hint": make_group_hint(comparison=">")})
    assert choose_group_average(shop_graph(), ORDERS, form_2) is None
    ordered = dataclasses.replace(
        ORDERS, sql_template=ORDERS.sql_template + '\nORDER BY "orders"."id" ASC'
    )
    request = read_group_compare_request(compare_group_parameters(ABOVE))
    assert choose_group_average(shop_graph(), ordered, request) is None
