"""Tests for enum labels on ColumnMetadata and in the fetcher (M5.03)."""

import pytest
from sqlalchemy import ARRAY, Enum, Integer, Text
from sqlalchemy.dialects import postgresql

from brutal_sql.db.postgres_fetcher import enum_labels_of
from brutal_sql.db.table_metadata import ColumnMetadata

LABELS = ("pending", "shipped", "cancelled")


def test_column_keeps_enum_labels_in_order() -> None:
    column = ColumnMetadata("status", "order_status", enum_values=LABELS)
    assert column.enum_values == LABELS


def test_column_has_no_labels_by_default() -> None:
    assert ColumnMetadata("note", "TEXT").enum_values == ()


@pytest.mark.parametrize(
    "labels", [["pending"], ("a", None), ("a", 3), ("a", "a"), ("", ""), "pending"]
)
def test_column_rejects_invalid_labels(labels: object) -> None:
    with pytest.raises(ValueError, match="'status'"):
        ColumnMetadata("status", "order_status", enum_values=labels)  # type: ignore


def test_column_accepts_an_empty_label() -> None:
    column = ColumnMetadata("status", "order_status", enum_values=("", "pending"))
    assert column.enum_values == ("", "pending")


def test_enum_labels_of_a_postgres_enum_keep_their_order() -> None:
    column_type = postgresql.ENUM(*LABELS, name="order_status")
    assert enum_labels_of(column_type) == LABELS


def test_enum_labels_keep_an_empty_label() -> None:
    column_type = postgresql.ENUM("", "a", name="blank_first")
    assert enum_labels_of(column_type) == ("", "a")


def test_enum_labels_of_a_generic_enum() -> None:
    assert enum_labels_of(Enum("on", "off", name="switch")) == ("on", "off")


@pytest.mark.parametrize(
    "column_type",
    [Integer(), Text(), ARRAY(postgresql.ENUM(*LABELS, name="order_status")), None],
)
def test_non_enum_types_have_no_labels(column_type: object) -> None:
    assert enum_labels_of(column_type) == ()
