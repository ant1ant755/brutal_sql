"""Tests for count_wording (ANT-134): the text a question is embedded with."""

import pytest

from brutal_sql.runtime import read_hints
from brutal_sql.runtime.count_wording import count_wording, counted_subject
from brutal_sql.runtime.operators.test_ratio import shop_graph

GRAPH = shop_graph()


def worded(question: str) -> str:
    """Return count_wording of question with its own hints."""
    return count_wording(question, read_hints(question), GRAPH)


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        (
            "the customer with the most orders",
            "the customer with the highest number of orders",
        ),
        (
            "customer with the fewest orders",
            "customer with the lowest number of orders",
        ),
        (
            "which customer has the least complaints",
            "which customer has the lowest number of complaints",
        ),
        (
            "the customers with the most order items",
            "the customers with the highest number of order items",
        ),
        (
            "the order with the Most complaint",
            "the order with the highest number of complaint",
        ),
    ],
)
def test_the_most_of_a_table_is_written_as_a_count(
    question: str, expected: str
) -> None:
    assert worded(question) == expected


@pytest.mark.parametrize(
    "question",
    [
        "the customer with the highest number of orders",
        "the customer from UK with the most orders",
        "the customer with the most orders per country",
        "the customer with the most total amount",
        "the order with the most recent complaint",
        "the most ordered customer",
        "customer with most orders",
        "the customer with the most orders and the fewest complaints",
        "latest 2 orders per customer",
        "which has the most orders",
        "the customer with the most orders that have complaints",
        "the customer with the most orders with order items",
        "which customer has the most orders received complaints",
        "the most orders",
    ],
)
def test_other_questions_are_kept_as_they_are(question: str) -> None:
    assert worded(question) == question


def test_hints_of_another_question_change_nothing_they_do_not_point_at() -> None:
    hints = read_hints("the most orders")
    assert count_wording("a customer", hints, GRAPH) == "a customer"


@pytest.mark.parametrize(
    ("question", "hints", "graph"),
    [
        (None, [], GRAPH),
        ("orders", None, GRAPH),
        ("orders", ["the most"], GRAPH),
        ("orders", [], "graph"),
    ],
)
def test_wrong_input_raises_type_error(
    question: object, hints: object, graph: object
) -> None:
    with pytest.raises(TypeError):
        count_wording(question, hints, graph)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("question", "subject"),
    [
        ("the customer with the most orders", "customer"),
        ("which customers have the fewest order items", "customer"),
        ("the order with the most complaints", "orders"),
        ("the order item with the most complaints", "order_items"),
    ],
)
def test_the_subject_is_the_first_table_of_a_counted_question(
    question: str, subject: str
) -> None:
    assert counted_subject(question, read_hints(question), GRAPH) == subject


@pytest.mark.parametrize(
    "question",
    [
        "the customer with the highest number of orders",
        "the customer from UK with the most orders",
        "the most orders",
        "latest order per customer",
    ],
)
def test_a_question_count_wording_keeps_has_no_subject(question: str) -> None:
    assert counted_subject(question, read_hints(question), GRAPH) is None


def test_counted_subject_raises_type_error_on_wrong_input() -> None:
    with pytest.raises(TypeError):
        counted_subject("orders", None, GRAPH)  # type: ignore[arg-type]
