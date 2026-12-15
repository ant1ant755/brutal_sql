"""Tests for enum labels on graph attributes (M5.03)."""

import pytest

from brutal_sql.graph import EntityAttribute, GraphError
from brutal_sql.graph.enum_labels import enum_labels_from_list, require_enum_labels

LABELS = ("pending", "shipped", "cancelled")


def test_attribute_keeps_enum_labels_in_order() -> None:
    attribute = EntityAttribute("status", "status", enum_values=LABELS)
    assert attribute.enum_values == LABELS


def test_attribute_has_no_labels_by_default() -> None:
    assert EntityAttribute("note", "note").enum_values == ()


@pytest.mark.parametrize(
    "labels",
    [["pending"], ("pending", ""), ("pending", 3), ("pending", "pending"), "pending"],
)
def test_attribute_rejects_invalid_labels(labels: object) -> None:
    with pytest.raises(GraphError, match="'status'"):
        EntityAttribute("status", "status", enum_values=labels)  # type: ignore


def test_require_enum_labels_accepts_unique_strings() -> None:
    require_enum_labels(LABELS, "orders.status")
    require_enum_labels((), "orders.note")


def test_require_enum_labels_names_the_owner_of_a_repeat() -> None:
    with pytest.raises(GraphError, match="orders.status enum labels repeat"):
        require_enum_labels(("a", "a"), "orders.status")


def test_labels_from_list_returns_a_tuple() -> None:
    assert enum_labels_from_list(list(LABELS), "orders.status") == LABELS


def test_labels_from_a_missing_key_are_empty() -> None:
    assert enum_labels_from_list(None, "orders.note") == ()


@pytest.mark.parametrize("value", ["pending", {"a": 1}, ["a", ""], ["a", None]])
def test_labels_from_list_reject_invalid_values(value: object) -> None:
    with pytest.raises(GraphError, match="orders.status"):
        enum_labels_from_list(value, "orders.status")
