"""Unit tests for the ValueSlot model (no database)."""

from datetime import date, datetime
from decimal import Decimal

import pytest

from brutal_sql.graph import (
    OPERATORS,
    GraphError,
    TableColumn,
    ValueSlot,
    ValueSlotError,
    ValueType,
    is_value_of,
)

COUNT_COLUMN = TableColumn("orders_by_customer", "count_orders")


def test_a_slot_defaults_to_a_number_with_every_operator() -> None:
    slot = ValueSlot("value1", COUNT_COLUMN)
    assert slot.value_type is ValueType.NUMBER
    assert slot.operators == (">", ">=", "<", "<=", "=", "<>")
    assert OPERATORS == slot.operators


def test_slot_ids_and_placeholders_pair_value_n_with_op_n() -> None:
    slot = ValueSlot("value12", COUNT_COLUMN)
    assert slot.number == 12
    assert slot.operator_slot_id == "op12"
    assert slot.value_placeholder == "{value12}"
    assert slot.operator_placeholder == "{op12}"


def test_operators_are_kept_in_the_standard_order() -> None:
    slot = ValueSlot("value1", COUNT_COLUMN, operators=["=", ">"])
    assert slot.operators == (">", "=")


@pytest.mark.parametrize("slot_id", ["value0", "value", "op1", "Value1", 1, None])
def test_a_bad_slot_id_is_rejected(slot_id: object) -> None:
    with pytest.raises(ValueSlotError, match="slot_id"):
        ValueSlot(slot_id, COUNT_COLUMN)


@pytest.mark.parametrize(
    "column", [("orders", "id"), TableColumn("", "id"), TableColumn("t", " "), None]
)
def test_a_bad_column_is_rejected(column: object) -> None:
    with pytest.raises(ValueSlotError):
        ValueSlot("value1", column)


def test_a_value_type_that_is_not_a_value_type_is_rejected() -> None:
    with pytest.raises(ValueSlotError, match="value_type"):
        ValueSlot("value1", COUNT_COLUMN, "number")


@pytest.mark.parametrize("operators", [(), ("LIKE",), (">", "!="), ">", None])
def test_unknown_or_missing_operators_are_rejected(operators: object) -> None:
    with pytest.raises(ValueSlotError, match="operator"):
        ValueSlot("value1", COUNT_COLUMN, operators=operators)


def test_value_slot_error_is_a_graph_error() -> None:
    assert issubclass(ValueSlotError, GraphError)


@pytest.mark.parametrize("value", [3, 0, -2, 2.5, Decimal("1.25")])
def test_numbers_are_accepted_by_a_number_slot(value: object) -> None:
    assert ValueSlot("value1", COUNT_COLUMN).accepts(value)


@pytest.mark.parametrize(
    "value",
    [True, "3", None, float("nan"), float("inf"), Decimal("NaN"), date(2026, 1, 1)],
)
def test_non_numbers_are_refused_by_a_number_slot(value: object) -> None:
    assert not ValueSlot("value1", COUNT_COLUMN).accepts(value)


def test_a_date_slot_takes_a_date_but_not_a_datetime_or_text() -> None:
    assert is_value_of(ValueType.DATE, date(2026, 3, 1))
    assert not is_value_of(ValueType.DATE, datetime(2026, 3, 1, 12))
    assert not is_value_of(ValueType.DATE, "2026-03-01")


def test_a_text_slot_takes_only_text() -> None:
    assert is_value_of(ValueType.TEXT, "it's")
    assert not is_value_of(ValueType.TEXT, 3)
    assert not is_value_of(ValueType.TEXT, None)
