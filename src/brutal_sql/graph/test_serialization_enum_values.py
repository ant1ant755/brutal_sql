"""Tests that graph JSON keeps enum labels (M5.03)."""

import json

import pytest

from brutal_sql.graph import ColumnRole, EntityAttribute, EntityNode, Graph, GraphError
from brutal_sql.graph.serialization import (
    graph_from_json,
    graph_to_dict,
    graph_to_json,
)

LABELS = ("pending", "shipped", "cancelled")


def make_status_graph(labels: tuple[str, ...] = LABELS) -> Graph:
    """Return a one-table graph whose status column is an enum."""
    attributes = [
        EntityAttribute("id", "id", ColumnRole.KEY),
        EntityAttribute("status", "status", ColumnRole.CATEGORY, labels),
        EntityAttribute("note", "note", ColumnRole.CATEGORY),
    ]
    return Graph("shop", [EntityNode("orders", attributes, primary_key=("id",))])


def status_dict(data: dict) -> dict:
    """Return the JSON dict of orders.status."""
    return data["nodes"][0]["attributes"][1]


def test_round_trip_keeps_labels_in_order() -> None:
    restored = graph_from_json(graph_to_json(make_status_graph()))
    attributes = restored.get_node("orders").attributes
    assert [attribute.enum_values for attribute in attributes] == [(), LABELS, ()]


def test_json_lists_labels_only_for_enum_columns() -> None:
    attributes = graph_to_dict(make_status_graph())["nodes"][0]["attributes"]
    assert ["enum_values" in attribute for attribute in attributes] == [
        False,
        True,
        False,
    ]
    assert attributes[1]["enum_values"] == list(LABELS)


def test_graph_without_enums_has_the_same_json_as_before() -> None:
    data = graph_to_dict(make_status_graph(labels=()))
    assert set(status_dict(data)) == {"name", "readable_name", "role"}


def test_json_without_enum_values_loads_with_no_labels() -> None:
    data = graph_to_dict(make_status_graph())
    del status_dict(data)["enum_values"]
    graph = graph_from_json(json.dumps(data))
    assert graph.get_node("orders").attributes[1].enum_values == ()


def test_round_trip_keeps_an_empty_label() -> None:
    graph = make_status_graph(labels=("", "pending"))
    restored = graph_from_json(graph_to_json(graph))
    assert restored.get_node("orders").attributes[1].enum_values == ("", "pending")


@pytest.mark.parametrize("value", ["pending", ["pending", "pending"], ["x", 1]])
def test_invalid_labels_in_json_name_the_column(value: object) -> None:
    data = graph_to_dict(make_status_graph())
    status_dict(data)["enum_values"] = value
    with pytest.raises(GraphError, match="orders.status"):
        graph_from_json(json.dumps(data))
