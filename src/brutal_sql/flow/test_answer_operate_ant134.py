"""ANT-134: embedded_text and asked_parts, helpers of answer_with_operators."""

from types import SimpleNamespace
from unittest.mock import Mock

from brutal_sql.flow.answer_operate import asked_parts, embedded_text
from brutal_sql.flow.prepared_schema import PreparedSchema
from brutal_sql.graph import TableColumn
from brutal_sql.runtime import read_hints
from brutal_sql.runtime.answer import ChosenVersion
from brutal_sql.runtime.answer_counted import groups_other_rows
from brutal_sql.runtime.operators.test_compare_grouped import LEFT_COUNT
from brutal_sql.runtime.operators.test_ratio import shop_graph
from brutal_sql.runtime.test_answer_counted import BY_AMOUNT, plain_version

GRAPH = shop_graph()


def prepared_with_graph() -> PreparedSchema:
    """Return a stand-in PreparedSchema that passes isinstance: the helpers
    read only its graph."""
    return Mock(spec=PreparedSchema, graph=GRAPH)


def chosen_of(candidate: object) -> ChosenVersion:
    """Return a ChosenVersion stand-in over candidate: asked_parts reads
    only its version."""
    return SimpleNamespace(version=plain_version(candidate))  # type: ignore


def test_embedded_text_reads_the_most_orders_as_a_count() -> None:
    assert (
        embedded_text(prepared_with_graph(), "the customer with the most orders")
        == "the customer with the highest number of orders"
    )


def test_embedded_text_keeps_input_it_cannot_read() -> None:
    question = "the customer with the most orders"
    assert embedded_text(SimpleNamespace(graph=GRAPH), question) == question
    assert embedded_text(prepared_with_graph(), None) is None
    assert embedded_text(prepared_with_graph(), "latest order") == "latest order"


def test_asked_parts_finds_a_total_and_groups_of_other_rows() -> None:
    question = "the order with the most complaints"
    assert groups_other_rows(plain_version(LEFT_COUNT), "orders", GRAPH)
    parts = asked_parts(
        prepared_with_graph(), question, read_hints(question), chosen_of(LEFT_COUNT)
    )
    assert parts == {"totals": (), "other_groups": "orders"}
    totals = asked_parts(
        prepared_with_graph(), "the lowest total quantity", [], chosen_of(BY_AMOUNT)
    )["totals"]
    assert [total.columns for total in totals] == [
        (TableColumn("order_items", "quantity"),)
    ]


def test_asked_parts_is_empty_for_a_plain_question_or_no_choice() -> None:
    question = "the customer with the most orders"
    hints = read_hints(question)
    empty = {"totals": (), "other_groups": None}
    assert asked_parts(prepared_with_graph(), question, hints, None) == empty
    chosen = chosen_of(LEFT_COUNT)
    assert asked_parts(prepared_with_graph(), question, hints, chosen) == empty
