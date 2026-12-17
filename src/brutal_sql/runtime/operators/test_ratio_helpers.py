"""Tests for the ratio operator's helpers (ANT-102), positive and negative."""

import dataclasses
from types import MappingProxyType

import pytest

from brutal_sql.graph import TableColumn
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators import choose_part_of_whole, choose_share
from brutal_sql.runtime.operators.ratio import (
    Ratio,
    can_take_ratio,
    has_positions,
    ratio_item,
    ratio_phrase,
    read_ratio_request,
)
from brutal_sql.runtime.operators.ratio_forms import (
    is_shareable,
    is_whole_count,
    single_key,
    splits_rows,
)
from brutal_sql.runtime.operators.ratio_sql import (
    counted_with_match,
    ratio_alias,
    total_over_groups,
)
from brutal_sql.runtime.operators.ratio_words import (
    graph_names,
    group_names,
    measure_names,
    named_tables,
    names_another_table,
    names_any,
)
from brutal_sql.runtime.operators.select_items import output_items
from brutal_sql.runtime.operators.test_ratio import (
    COUNT_BY_COUNTRY,
    ORDERS_WITH_COMPLAINTS,
    SUM_BY_COUNTRY,
    make_hint,
    shop_graph,
)

GRAPH = shop_graph()
PART = "percentage of orders that got a complaint"
SHARE = "share of total amount by country"


def items_of(candidate: object) -> dict:
    """Return the candidate's output items by name."""
    return {item.name: item for item in output_items(GRAPH, candidate)}


def hint_at(start: int) -> Hint:
    """Return a ratio hint whose words start at start."""
    return make_hint(True, start)


def test_choose_part_of_whole_finds_the_part_and_its_key() -> None:
    form = choose_part_of_whole(GRAPH, ORDERS_WITH_COMPLAINTS, hint_at(0), PART)
    assert form is not None
    assert (form.part_table, form.part_key, form.index) == ("complaints", "id", 0)
    assert choose_part_of_whole(GRAPH, SUM_BY_COUNTRY, hint_at(0), PART) is None


def test_choose_share_finds_the_measure_and_group() -> None:
    form = choose_share(GRAPH, SUM_BY_COUNTRY, hint_at(0), SHARE)
    assert form is not None
    assert (form.measure.name, form.group.name, form.index) == (
        "agg1",
        "customer.country",
        1,
    )
    assert choose_share(GRAPH, ORDERS_WITH_COMPLAINTS, hint_at(0), SHARE) is None


def test_whole_count_and_single_key() -> None:
    count = items_of(ORDERS_WITH_COMPLAINTS)["count_orders"]
    candidate = ORDERS_WITH_COMPLAINTS
    assert is_whole_count(GRAPH, candidate, count, {"complaints"})
    assert not is_whole_count(GRAPH, candidate, count, {"orders"})
    agg = items_of(SUM_BY_COUNTRY)["agg1"]
    assert not is_whole_count(GRAPH, SUM_BY_COUNTRY, agg, set())
    assert single_key(GRAPH, "complaints") == "id"
    assert single_key(GRAPH, "nowhere") is None


def test_named_tables_lists_tables_after_the_hint_once() -> None:
    question = "complaints: share of orders with a complaint and orders"
    assert named_tables(GRAPH, hint_at(12), question) == ["orders", "complaints"]
    assert named_tables(GRAPH, hint_at(0), "share of amounts") == []


def test_graph_names_holds_tables_and_columns() -> None:
    names = graph_names(GRAPH)
    assert {"order", "orders", "country", "total amount"} <= set(names)
    assert "" not in names and "product" not in names


def test_is_shareable_takes_sum_and_distinct_count_only() -> None:
    assert is_shareable(items_of(SUM_BY_COUNTRY)["agg1"])
    assert is_shareable(items_of(COUNT_BY_COUNTRY)["count_orders"])
    average = dataclasses.replace(
        items_of(SUM_BY_COUNTRY)["agg1"], expression='AVG("orders"."total_amount")'
    )
    assert not is_shareable(average)


def test_splits_rows_needs_every_row_and_to_one_groups() -> None:
    items = items_of(SUM_BY_COUNTRY)
    assert splits_rows(GRAPH, SUM_BY_COUNTRY, items["agg1"], items["customer.country"])
    customer_measure = dataclasses.replace(
        items["agg1"],
        column=TableColumn("customer", "total_amount"),
    )
    group = items["customer.country"]
    assert not splits_rows(GRAPH, SUM_BY_COUNTRY, customer_measure, group)


def test_names_another_table() -> None:
    items = items_of(SUM_BY_COUNTRY)
    used = (items["agg1"], items["customer.country"])
    assert not names_another_table(GRAPH, hint_at(0), SHARE, used)
    question = "share of total amount of complaints by country"
    assert names_another_table(GRAPH, hint_at(0), question, used)


def test_group_and_measure_names() -> None:
    by_customer = dataclasses.replace(
        items_of(SUM_BY_COUNTRY)["customer.country"],
        column=TableColumn("customer", "id"),
    )
    assert "customer" in group_names(GRAPH, by_customer)
    country = group_names(GRAPH, items_of(SUM_BY_COUNTRY)["customer.country"])
    assert "country" in country and "customer" not in country
    assert "orders" in measure_names(items_of(COUNT_BY_COUNTRY)["count_orders"])
    assert "orders" not in measure_names(items_of(SUM_BY_COUNTRY)["agg1"])


def test_names_any_matches_whole_words_only() -> None:
    assert names_any("share of total amount", ("total amount",))
    assert not names_any("share of total amounts", ("total amount",))


def test_can_take_ratio_needs_a_plain_aggregation() -> None:
    assert can_take_ratio(SUM_BY_COUNTRY)
    assert not can_take_ratio(dataclasses.replace(SUM_BY_COUNTRY, shape_id=""))


def test_read_ratio_request_checks_hint_and_question() -> None:
    request = read_ratio_request({"hint": make_hint(False), "question": "a % b"})
    assert request is not None and request.percent is True
    assert read_ratio_request({"question": SHARE}) is None
    assert read_ratio_request({"hint": make_hint(False), "question": 3}) is None
    with pytest.raises(OperatorError):
        read_ratio_request({"hint": "share", "question": SHARE})


def test_has_positions_needs_matched_words() -> None:
    assert has_positions(make_hint(True))
    bad = Hint("ratio", MappingProxyType({"percent": True}), ("share",), "t")
    assert not has_positions(bad)


def test_ratio_item_and_phrase_for_each_form() -> None:
    part = choose_part_of_whole(GRAPH, ORDERS_WITH_COMPLAINTS, hint_at(0), PART)
    share = choose_share(GRAPH, SUM_BY_COUNTRY, hint_at(0), SHARE)
    assert ratio_phrase(Ratio(part, True)) == "percentage of orders with complaints"
    assert ratio_phrase(Ratio(share, False)) == "share of total amount by country"
    assert "FILTER (WHERE" in ratio_item(Ratio(part, False))
    assert "OVER ()" in ratio_item(Ratio(share, True))
    assert "OVER ()" not in ratio_item(Ratio(part, True))


def test_sql_pieces_quote_names_and_use_constant_aliases() -> None:
    assert ratio_alias(True) == "percentage" and ratio_alias(False) == "ratio"
    assert counted_with_match("COUNT(x)", "complaints", "id") == (
        'COUNT(x) FILTER (WHERE "complaints"."id" IS NOT NULL)'
    )
    quoted = counted_with_match("COUNT(x)", 'bad"; DROP', "id")
    assert '"bad""; DROP"."id"' in quoted
    assert total_over_groups("SUM(x)") == "SUM(SUM(x)) OVER ()"
