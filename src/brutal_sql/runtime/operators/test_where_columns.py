"""Tests for choosing the column a WHERE value filters (ANT-96)."""

from brutal_sql.runtime import extract_values
from brutal_sql.runtime.operators import choose_column, fits, output_items
from brutal_sql.runtime.operators.test_where import (
    COUNT_BY_CUSTOMER,
    FULL_ORDERS,
    orders_candidate,
    shop_graph,
)
from brutal_sql.runtime.operators.where_columns import mention_names


def first_value(question: str):
    return extract_values(question, shop_graph())[0]


def test_each_kind_fits_its_column() -> None:
    items = {item.name: item for item in output_items(shop_graph(), FULL_ORDERS)}
    assert fits(items["orders.status"], first_value("status pending"))
    assert fits(items["orders.ordered_at"], first_value("after March 2024"))
    assert fits(items["orders.total_amount"], first_value("more than 3"))


def test_kinds_never_fit_the_wrong_column() -> None:
    items = {item.name: item for item in output_items(shop_graph(), FULL_ORDERS)}
    assert not fits(items["orders.id"], first_value("more than 3"))
    assert not fits(items["orders.status"], first_value("more than 3"))
    assert not fits(items["orders.total_amount"], first_value("after March 2024"))
    assert not fits(items["orders.total_amount"], first_value("status pending"))


def test_nearest_named_column_wins_over_output_order() -> None:
    items = output_items(shop_graph(), orders_candidate("discount", "total_amount"))
    question = "orders with a discount, total amount more than 3"
    value = extract_values(question, shop_graph())[0]
    assert choose_column(items, value, question).name == "orders.total_amount"
    assert choose_column(items, value).name == "orders.discount"


def test_count_is_named_by_its_table() -> None:
    count = output_items(shop_graph(), COUNT_BY_CUSTOMER)[1]
    assert mention_names(count) == ("number of orders", "orders")


def test_no_fitting_column_gives_none() -> None:
    items = output_items(shop_graph(), orders_candidate("id", "status"))
    assert choose_column(items, first_value("more than 3"), "more than 3") is None
    assert choose_column((), first_value("more than 3")) is None
