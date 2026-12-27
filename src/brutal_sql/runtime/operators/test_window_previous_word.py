"""Tests for the word after "previous" (ANT-133), on the hand-built shop
graph of test_window.py."""

import pytest

from brutal_sql.graph import ColumnRole, EntityAttribute, EntityNode, Graph
from brutal_sql.graph.mirror import MirrorSource
from brutal_sql.runtime import read_hints
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operators import possessive_window_hint
from brutal_sql.runtime.operators.test_window import OPERATOR, shop_graph
from brutal_sql.runtime.operators.window_previous_word import (
    graph_words,
    names_what_follows,
)

GRAPH = shop_graph()


def window_hint(question: str) -> Hint:
    """Return the question's first window hint."""
    return next(h for h in read_hints(question) if h.operator == "window")


@pytest.mark.parametrize(
    "question",
    [
        "orders with time since previous order",
        "orders with time since previous orders per customer",
        "orders with time since previous order items",
        "orders with time since previous placed order",
        "complaints with time since previous filed complaint",
        "orders with time since previous shipped order",
        "orders with time since last purchase",
        "orders with days since previous date",
        "orders with time since previous one",
        "orders with time since previous row per customer",
        "orders with time since previous for each customer",
        "orders with time since previous, per customer",
        "orders with time since previous",
        "orders with time since previous 2 orders",
        "orders with time since previous day",
        "orders with time since previous customer",
        "orders with time since previous total amount",
        "orders with time since previous paid order",
        "orders with time since last sold order",
        "orders with time since previous big order",
        "orders with time since previous ordering",
        "orders with time since previous booking",
        "complaints with time since previous ticket",
        "orders with time since previous bill",
        "orders with time since previous receipt",
        "orders with time since previous deal",
        "orders with time since previous shipment",
        "orders with time since previous shopping",
        "orders with time since previous red",
        "complaints with time since previous review",
        "orders with running total of total amount per customer",
    ],
)
def test_a_word_off_the_deny_list_keeps_the_window(question: str) -> None:
    assert names_what_follows(GRAPH, window_hint(question), question)
    assert OPERATOR.hint_names_a_row(window_hint(question), question)


@pytest.mark.parametrize(
    "question",
    [
        "time since previous holiday",
        "orders with time since previous holiday per customer",
        "orders with time since last holiday",
        "orders with days since previous holidays",
        "orders with time since previous visit",
        "orders with time since previous month",
        "orders with time since previous holiday season",
        "orders with time since previous trip",
        "orders with time since previous year",
        "orders with time since previous weeks",
        "orders with time since previous vacation",
        "orders with time since previous season",
        "orders with time since previous wedding",
        "orders with time since previous meeting",
        "orders with time since previous evening",
    ],
)
def test_a_deny_list_word_that_names_nothing_in_the_graph_is_refused(
    question: str,
) -> None:
    assert not names_what_follows(GRAPH, window_hint(question), question)
    assert not OPERATOR.hint_names_a_row(window_hint(question), question)


def test_the_possessive_hint_reads_the_word_after_its_span() -> None:
    fine = "days between each order and the customer's previous order"
    assert names_what_follows(GRAPH, possessive_window_hint(fine), fine)
    odd = "days between each order and the customer's previous holiday"
    assert not names_what_follows(GRAPH, possessive_window_hint(odd), odd)


def test_graph_words_are_singular_table_and_column_words() -> None:
    words = graph_words(GRAPH)
    assert {"order", "customer", "item", "complaint", "amount", "country"} <= words
    assert "holiday" not in words


def with_nodes(*nodes: EntityNode) -> Graph:
    """Return the shop graph with nodes added."""
    return Graph("shop", [*shop_graph().nodes, *nodes])


def test_a_deny_list_word_that_names_a_graph_table_or_column_is_fine() -> None:
    graph = with_nodes(
        EntityNode("visits", [EntityAttribute("id", "id", ColumnRole.KEY)]),
        EntityNode("calendar", [EntityAttribute("month", "month", ColumnRole.KEY)]),
    )
    for question in (
        "orders with time since previous visit",
        "orders with time since previous month",
    ):
        assert names_what_follows(graph, window_hint(question), question)


def test_graph_words_skip_mirror_and_derived_nodes() -> None:
    mirror = MirrorSource("customer", "id", "id", (("id", "id"),))
    attribute = EntityAttribute("id", "id", ColumnRole.KEY)
    graph = with_nodes(EntityNode("managers", [attribute], mirror_of=mirror))
    assert "manager" not in graph_words(graph)
    assert "manager" in graph_words(with_nodes(EntityNode("managers", [attribute])))
