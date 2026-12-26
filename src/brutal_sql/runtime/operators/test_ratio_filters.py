"""A share question with a filter no share keeps is refused (ANT-132)."""

import pytest

from brutal_sql.graph import ColumnRole, EntityAttribute, EntityNode, Graph
from brutal_sql.runtime.operators.ratio_filters import (
    FILTER_WORDS,
    drops_a_filter,
    known_words,
)
from brutal_sql.runtime.operators.test_ratio_group_words import GRAPH


def enum_graph() -> Graph:
    """Return one customer table whose country is an enum of UK, New Zealand."""
    country = EntityAttribute(
        "country", "country", ColumnRole.CATEGORY, ("UK", "New Zealand")
    )
    node = EntityNode(
        "customer",
        [EntityAttribute("id", "id", ColumnRole.KEY), country],
        primary_key=("id",),
    )
    return Graph("shop", [node])


@pytest.mark.parametrize(
    "question",
    [
        "share of employees by name in sales",
        "share of employees in sales by name",
        "share of quantity by order date for the marketing team",
        "share of quantity by country with discounts",
        "share of quantity by country from 2026",
        "share of quantity by country during each winter",
        "share of quantity by country In Sales",
    ],
)
def test_a_filter_on_an_unknown_word_is_dropped(question: str) -> None:
    assert drops_a_filter(GRAPH, question)


@pytest.mark.parametrize(
    "question",
    [
        "share of quantity by country",
        "share of total amount by country of the customer",
        "share of total amount by country in percent",
        "share of total amount by country, as a percentage",
        "share of quantity by title, please",
        "share of total amount for each customer name",
        "share of orders for every country",
        "share of orders in % by country",
        "share of orders with an employee by country",
        "share of orders from all customers by country",
        "share of quantity by ordered at",
        "share of quantity in total by country",
    ],
)
def test_names_and_ratio_words_are_no_dropped_filter(question: str) -> None:
    assert not drops_a_filter(GRAPH, question)


def test_an_enum_label_is_a_known_word() -> None:
    graph = enum_graph()
    assert not drops_a_filter(graph, "share of customers by country in UK")
    assert not drops_a_filter(graph, "share of customers by country in New Zealand")
    assert drops_a_filter(graph, "share of customers by country in France")
    assert drops_a_filter(GRAPH, "share of customers by country in UK")


def test_known_words_hold_names_plurals_labels_and_ratio_words() -> None:
    words = known_words(enum_graph())
    assert {"customer", "customers", "country", "countries"} <= words
    assert {"uk", "new", "zealand", "percent", "total"} <= words
    assert "sales" not in words and "France" not in words


def test_of_and_or_are_no_filter_words() -> None:
    assert {"in", "for", "with", "from"} <= FILTER_WORDS
    assert not {"of", "and", "or"} & FILTER_WORDS
