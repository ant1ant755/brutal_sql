"""asks_for_share: the question asks for exactly this share (ANT-132)."""

import pytest

from brutal_sql.graph import Graph, TableColumn
from brutal_sql.runtime.operators.ratio_forms import asks_for_share
from brutal_sql.runtime.operators.select_items import OutputItem
from brutal_sql.runtime.operators.test_ratio import ratio_parameters
from brutal_sql.runtime.operators.test_ratio_group_words import COUNTRY, GRAPH, KEY
from brutal_sql.runtime.operators.test_ratio_mirror_words import (
    COUNT,
    STAFF,
    name_of,
)

ORDERS = OutputItem(
    "count_orders", "COUNT", TableColumn("orders", "id"), KEY, "number of orders"
)


def asks(graph: Graph, question: str, used: tuple[OutputItem, OutputItem]) -> bool:
    """Return asks_for_share for question's ratio hint."""
    hint = ratio_parameters(question)["hint"]
    return asks_for_share(graph, hint, question, used)


@pytest.mark.parametrize(
    "question",
    [
        "share of orders by country",
        "share of orders for each country",
        "share of orders by country in our shop",
    ],
)
def test_a_question_naming_the_share_asks_for_it(question: str) -> None:
    assert asks(GRAPH, question, (ORDERS, COUNTRY))


@pytest.mark.parametrize(
    "question",
    ["share of employees by name", "share of employees by names in percent"],
)
def test_a_name_the_mirror_fix_opened_asks_for_the_share(question: str) -> None:
    assert asks(STAFF, question, (COUNT, name_of("employee")))


@pytest.mark.parametrize(
    "question",
    [
        "share of orders by customer country of employees",
        "share of orders by order",
        "share by country of the orders",
        "share of orders",
    ],
)
def test_another_table_or_a_group_not_named_is_no_share(question: str) -> None:
    assert not asks(GRAPH, question, (ORDERS, COUNTRY))


def test_a_filter_dropped_on_a_name_the_mirror_fix_opened_is_no_share() -> None:
    question = "share of employees by name in sales"
    assert not asks(STAFF, question, (COUNT, name_of("employee")))
    assert not asks(STAFF, "share of managers by name", (COUNT, name_of("managers")))
