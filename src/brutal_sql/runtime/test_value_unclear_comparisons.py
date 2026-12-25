"""ANT-126: a negation further back makes a comparison unclear; "no more
than" is "<="; a year after a bare word ("over 2024") is no amount."""

from datetime import date

import pytest

from brutal_sql.graph import ColumnRole, EntityAttribute, EntityNode, Graph
from brutal_sql.graph.mirror import MirrorSource
from brutal_sql.runtime import extract_values
from brutal_sql.runtime.hints import MatchedWords
from brutal_sql.runtime.operators import WhereOperator
from brutal_sql.runtime.operators.test_where import FULL_ORDERS, shop_graph
from brutal_sql.runtime.operators.test_where_guards import tree_graph
from brutal_sql.runtime.value_comparisons import is_bare_year, plain_comparisons
from brutal_sql.runtime.value_model import DateRange, Value, ValueKind
from brutal_sql.runtime.value_negations import (
    governs_what_follows,
    is_table_word,
    is_unclear_comparison,
    table_words,
)
from brutal_sql.runtime.values import plain_question


def negation_graph() -> Graph:
    """Return customer, orders, order_items, products and complaints."""
    complaints = [
        EntityAttribute("id", "id", ColumnRole.KEY),
        EntityAttribute("order_id", "order_id", ColumnRole.KEY),
    ]
    return Graph(
        "shop",
        [
            *tree_graph().nodes,
            EntityNode("complaints", complaints, primary_key=("id",)),
        ],
    )


TABLES = table_words(negation_graph())


def first_value(question: str) -> Value:
    """Return the first value of the question on the shop graph."""
    return extract_values(question, shop_graph())[0]


@pytest.mark.parametrize(
    "question",
    [
        "orders that are not in any way over 7",
        "orders with total amount not at all much over 7",
        "orders not after March 2024",
        "orders that never had a total amount of at least 7",
        "orders with total amount never more than 7",
        "orders not placed after January 2026",
        "orders without any doubt more than 7",
        "orders not in January 2026",
        "total amount not 7",
    ],
)
def test_a_negation_before_the_comparison_words_is_unclear(question: str) -> None:
    assert is_unclear_comparison(question, first_value(question), negation_graph())
    assert plain_question(question, negation_graph())[1]


@pytest.mark.parametrize(
    "question",
    [
        "orders with total amount not much over 7",
        "orders with total amount isn't really under 7",
    ],
)
def test_a_negation_a_word_or_two_before_a_bare_word_is_still_unclear(
    question: str,
) -> None:
    assert is_unclear_comparison(question, first_value(question), negation_graph())


@pytest.mark.parametrize(
    "question",
    [
        "orders with total amount over 7",
        "orders with total amount not over 7",
        "orders with total amount isn't under 7",
        "orders with total amount no more than 7",
        "orders with total amount not less than 7",
        "orders with total amount 7",
        "orders with no complaints in January 2026",
        "notable orders with total amount over 7",
        "orders with a note and total amount more than 7",
        "orders with no complaints and total amount more than 7",
        "orders that have no complaints with total amount more than 7",
        "orders with no complaints with total amount at least 7",
        "orders with no complaints placed after January 2026",
        "products never ordered with unit price more than 2",
        "orders without complaints and total amount more than 7",
        "customers with no complaints and more than 1 orders",
        "orders with total amount at least 7 that have no complaints",
        "orders with no complaints after January 2026",
        "orders without complaints after January 2026",
        "orders with no complaint after January 2026",
        "orders with no complaints made after January 2026",
        "products never ordered priced more than 2",
        "products not ordered having unit price over 2",
        "products with no order items costing more than 2",
    ],
)
def test_a_clear_comparison_or_no_comparison_is_not_unclear(question: str) -> None:
    graph = negation_graph()
    assert not is_unclear_comparison(question, first_value(question), graph)
    assert not plain_question(question, graph)[1]


@pytest.mark.parametrize(
    ("question", "comparison", "words"),
    [
        ("orders with total amount no more than 7", "<=", "no more than"),
        ("orders with total amount not more than 7", "<=", "not more than"),
        ("orders with total amount not  more than 7", "<=", "not  more than"),
        ("orders with total amount no greater than 7", "<=", "no greater than"),
        ("orders with total amount no less than 7", ">=", "no less than"),
        ("orders with total amount not less than 7", ">=", "not less than"),
        ("orders with total amount no fewer than 7", ">=", "no fewer than"),
        ("orders with total amount not fewer than 7", ">=", "not fewer than"),
    ],
)
def test_no_more_than_pairs_at_most_and_no_less_than_at_least(
    question: str, comparison: str, words: str
) -> None:
    value = first_value(question)
    assert (value.value, value.comparison) == (7, comparison)
    assert value.comparison_words is not None
    assert value.comparison_words.text == words


def test_where_binds_no_more_than_as_at_most() -> None:
    question = "orders with total amount no more than 7"
    parameters = {"value": first_value(question), "question": question}
    filtered, values = WhereOperator(shop_graph()).apply_with_values(
        FULL_ORDERS, parameters
    )
    assert filtered.value_slots[-1].operators == ("<=",)
    assert values == {"value1": 7}


def test_where_filters_nothing_on_an_unclear_comparison() -> None:
    question = "orders not after March 2024"
    parameters = {"value": first_value(question), "question": question}
    assert not WhereOperator(shop_graph()).applies_to(FULL_ORDERS, parameters)


@pytest.mark.parametrize(
    "question", ["orders over 2024", "orders above 1900", "orders below 2099"]
)
def test_a_whole_number_year_after_a_bare_word_is_a_bare_year(question: str) -> None:
    assert is_bare_year(first_value(question))


@pytest.mark.parametrize(
    "question",
    [
        "orders over 100",
        "orders over 2100",
        "orders over 1899",
        "orders more than 2024",
        "orders over 2024.50",
        "orders in 2024",
        "orders 2024",
    ],
)
def test_other_numbers_and_dates_are_no_bare_year(question: str) -> None:
    assert not is_bare_year(first_value(question))


def test_a_date_value_is_no_bare_year() -> None:
    words = MatchedWords("2024", 12, 16)
    year = DateRange(date(2024, 1, 1), date(2025, 1, 1))
    date_value = Value(
        ValueKind.DATE, year, words, (), ">", MatchedWords("over", 7, 11)
    )
    assert not is_bare_year(date_value)


def test_plain_comparisons_keeps_a_bare_year_as_it_is() -> None:
    question = "orders with total amount over 2024"
    values = extract_values(question, shop_graph())
    assert plain_comparisons(question, values) == question
    assert plain_question(question, shop_graph()) == (question, False)


@pytest.mark.parametrize(
    "text",
    [
        "orders that are not in any way ",
        "orders not ",
        "orders not placed ",
        "orders that never had a total amount of ",
        "orders without any doubt ",
        "no complaints and orders not ",
    ],
)
def test_a_negation_with_no_table_word_after_it_governs(text: str) -> None:
    assert governs_what_follows(text, TABLES)


@pytest.mark.parametrize(
    "text",
    [
        "orders with no complaints ",
        "orders with no complaint ",
        "orders without complaints made ",
        "products never ordered priced ",
        "products not ordered having unit price ",
        "products with no order items costing ",
        "orders with total amount ",
        "notable orders with total amount ",
        "",
    ],
)
def test_an_anti_join_phrase_or_no_negation_does_not_govern(text: str) -> None:
    assert not governs_what_follows(text, TABLES)


def test_without_table_words_every_negation_further_back_governs() -> None:
    assert governs_what_follows("orders with no complaints ")
    question = "orders with no complaints after January 2026"
    assert is_unclear_comparison(question, first_value(question))


def test_table_words_come_from_real_tables_only() -> None:
    assert TABLES == {"customer", "order", "item", "product", "complaint"}
    mirror = EntityNode(
        "managers",
        [EntityAttribute("id", "id", ColumnRole.KEY)],
        mirror_of=MirrorSource("employee", "manager_id", "id", (("id", "id"),)),
    )
    employee = EntityNode(
        "employee",
        [
            EntityAttribute("id", "id", ColumnRole.KEY),
            EntityAttribute("manager_id", "manager_id", ColumnRole.KEY),
        ],
        primary_key=("id",),
    )
    graph = Graph("shop", [*shop_graph().nodes, employee, mirror])
    assert table_words(graph) == {"customer", "order", "employee"}
    assert table_words(None) == frozenset()


def test_table_words_refuses_what_is_not_a_graph() -> None:
    with pytest.raises(TypeError, match="graph must be a Graph"):
        table_words("shop")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("complaints", True),
        ("Complaint", True),
        ("ordered", True),
        ("items", True),
        ("placed", False),
        ("priced", False),
        ("amount", False),
        ("orderly", False),
    ],
)
def test_is_table_word(word: str, expected: bool) -> None:
    assert is_table_word(word, TABLES) is expected
