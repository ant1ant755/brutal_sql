"""Tests for extracting the values of a question (ANT-95)."""

from datetime import date
from decimal import Decimal

import pytest

from brutal_sql.graph import (
    EntityAttribute,
    EntityNode,
    Graph,
    TableColumn,
    ValueSlot,
)
from brutal_sql.graph.value_slot import is_value_of
from brutal_sql.runtime import (
    DateRange,
    OperatorError,
    ValueKind,
    extract_values,
    read_hints,
)
from brutal_sql.sql.value_slot_sql import ValueSlotTemplate, fill_value_slots

ORDERS_STATUS = TableColumn("orders", "status")


def shop_graph(*labels: str) -> Graph:
    """Return a shop graph whose orders.status has the given enum labels."""
    status_labels = labels or ("pending", "shipped", "cancelled")
    return Graph(
        "shop",
        [
            EntityNode(
                "orders",
                [
                    EntityAttribute("id", "id"),
                    EntityAttribute("status", "status", enum_values=status_labels),
                    EntityAttribute("total_amount", "total amount"),
                ],
                primary_key=("id",),
            )
        ],
    )


def summary(question: str) -> list[tuple[ValueKind, object, str | None]]:
    """Return each value as (kind, value, comparison)."""
    return [
        (value.kind, value.value, value.comparison)
        for value in extract_values(question, shop_graph())
    ]


def test_orders_after_march_2024_with_status_pending() -> None:
    question = "orders after March 2024 with status pending"
    march, pending = extract_values(question, shop_graph())
    assert march.kind is ValueKind.DATE
    assert march.value == DateRange(date(2024, 3, 1), date(2024, 4, 1))
    assert march.comparison in (">=", ">")
    assert march.comparison_words.text == "after"
    assert march.words.text == "March 2024"
    assert pending.kind is ValueKind.ENUM and pending.value == "pending"
    assert pending.columns == (ORDERS_STATUS,)
    assert question[pending.words.start : pending.words.end] == "pending"


@pytest.mark.parametrize(
    "question",
    ["", "list all customers", "the 3rd order", "unpending orders", "on 2024-02-30"],
)
def test_no_match_gives_an_empty_list(question: str) -> None:
    assert extract_values(question, shop_graph()) == []


def test_more_than_3_orders() -> None:
    assert summary("customers with more than 3 orders") == [(ValueKind.NUMBER, 3, ">")]


def test_between_10_and_20() -> None:
    assert summary("total amount between 10 and 20") == [
        (ValueKind.NUMBER, 10, ">="),
        (ValueKind.NUMBER, 20, "<="),
    ]


def test_an_iso_date_is_one_date_not_three_numbers() -> None:
    [value] = extract_values("orders before 2024-03-01", shop_graph())
    assert value.kind is ValueKind.DATE and value.comparison == "<"
    assert value.value == DateRange(date(2024, 3, 1), date(2024, 3, 2))


def test_a_year_after_a_date_word_is_a_date_not_a_number() -> None:
    assert summary("orders in 2023") == [
        (ValueKind.DATE, DateRange(date(2023, 1, 1), date(2024, 1, 1)), None)
    ]


def test_a_year_like_count_stays_a_number() -> None:
    assert summary("more than 2023 orders") == [(ValueKind.NUMBER, 2023, ">")]


def test_a_number_in_a_top_n_hint_is_not_a_value() -> None:
    assert summary("top 3 orders") == []
    assert summary("latest five orders with total more than 7") == [
        (ValueKind.NUMBER, 7, ">")
    ]


def test_values_of_every_kind_are_ordered_by_position() -> None:
    found = summary("shipped orders with at least 2.5 since 2020")
    assert [kind for kind, _, _ in found] == [
        ValueKind.ENUM,
        ValueKind.NUMBER,
        ValueKind.DATE,
    ]
    assert found[1] == (ValueKind.NUMBER, Decimal("2.5"), ">=")


def test_an_enum_label_that_is_a_number_word_is_an_enum() -> None:
    graph = shop_graph("one", "two")
    [value] = extract_values("orders with status one", graph)
    assert value.kind is ValueKind.ENUM and value.value == "one"


def test_given_hints_are_used_instead_of_reading_them() -> None:
    question = "more than 3 orders"
    assert extract_values(question, shop_graph(), hints=[])[0].comparison is None
    given = read_hints(question)
    assert extract_values(question, shop_graph(), given)[0].comparison == ">"


def test_every_value_passes_the_bound_parameter_type_check() -> None:
    question = "shipped orders between 2024-01-01 and March 2024 with more than 3.5"
    values = extract_values(question, shop_graph())
    assert {value.kind for value in values} == set(ValueKind)
    for value in values:
        bounds = (
            (value.value.start, value.value.end)
            if value.kind is ValueKind.DATE
            else (value.value,)
        )
        assert all(is_value_of(value.value_type, bound) for bound in bounds)


def test_an_extracted_label_reaches_sql_only_as_a_parameter() -> None:
    label = "it's late'); DROP TABLE orders; --"
    [value] = extract_values(f"orders that are {label}", shop_graph(label))
    slot = ValueSlot("value1", value.columns[0], value.value_type)
    template = ValueSlotTemplate(
        'SELECT 1 WHERE "orders"."status" {op1} {value1}', (slot,)
    )
    filled = fill_value_slots(template, {"op1": "=", "value1": value.value})
    assert filled.sql == 'SELECT 1 WHERE "orders"."status" = %(value1)s'
    assert filled.parameters == {"value1": label}


@pytest.mark.parametrize(
    "question, graph, hints, message",
    [
        (42, shop_graph(), None, "question must be a string, got int"),
        ("pending", "shop", None, "graph must be a Graph, got str"),
        ("pending", shop_graph(), ["secret hint"], "sequence of Hint"),
        ("pending", shop_graph(), "secret hint", "sequence of Hint"),
    ],
)
def test_invalid_input_is_rejected_without_repeating_it(
    question: object, graph: object, hints: object, message: str
) -> None:
    with pytest.raises(OperatorError, match=message) as raised:
        extract_values(question, graph, hints)  # type: ignore[arg-type]
    assert "secret" not in str(raised.value), "message repeats the input"


def test_between_a_month_and_a_year_pairs_two_dates() -> None:
    assert summary("orders between March 2024 and 2025") == [
        (ValueKind.DATE, DateRange(date(2024, 3, 1), date(2024, 4, 1)), ">="),
        (ValueKind.DATE, DateRange(date(2025, 1, 1), date(2026, 1, 1)), "<="),
    ]


def test_between_values_of_different_kinds_pairs_nothing() -> None:
    assert summary("between March 2024 and 7") == [
        (ValueKind.DATE, DateRange(date(2024, 3, 1), date(2024, 4, 1)), None),
        (ValueKind.NUMBER, 7, None),
    ]


def test_more_than_1000_with_a_comma_gives_no_wrong_number() -> None:
    assert summary("more than 1,000 orders") == []
