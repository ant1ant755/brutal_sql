"""Tests for saving and loading aggregation shapes as JSON (no database)."""

import json
from collections.abc import Callable
from typing import Any

import pytest

from brutal_sql.flow import NamedShape, generate_aggregation_shapes
from brutal_sql.flow.test_aggregation_shapes import chain, keyed_graph
from brutal_sql.graph import (
    AggregationShapeError,
    AggSlot,
    JoinTree,
    TreeEdge,
    aggregation_shapes_from_json,
    aggregation_shapes_to_json,
)
from brutal_sql.graph.test_join_tree import ORDERS_CUSTOMER

Data = dict[str, Any]
Change = Callable[[Data], object]


def saved_shapes() -> tuple[str, list[NamedShape]]:
    """JSON text and the shapes of the customers-orders-items chain."""
    graph = keyed_graph()
    shapes = generate_aggregation_shapes(graph, chain(graph), 1, 2)
    return aggregation_shapes_to_json(shapes, schema_name="shop"), shapes


def reload(text: str) -> list[tuple[str, Any]]:
    """Load text back against the chain tree."""
    graph = keyed_graph()
    return aggregation_shapes_from_json(text, graph, [chain(graph)])


def edited(change: Change) -> str:
    """The saved JSON with change applied to its parsed data."""
    data = json.loads(saved_shapes()[0])
    change(data)
    return json.dumps(data)


def test_round_trip_gives_equal_shapes() -> None:
    text, shapes = saved_shapes()
    assert shapes
    assert reload(text) == [(named.shape_id, named.shape) for named in shapes]


def test_the_text_is_stable() -> None:
    assert saved_shapes()[0] == saved_shapes()[0]
    text = saved_shapes()[0]
    assert aggregation_shapes_to_json(reload(text), schema_name="shop") == text


def test_an_empty_list_round_trips() -> None:
    text = aggregation_shapes_to_json([], schema_name="shop")
    assert reload(text) == []


@pytest.mark.parametrize("version", [2, 0, None, "1"])
def test_an_unknown_format_version_is_rejected(version: object) -> None:
    text = edited(lambda data: data.update(format_version=version))
    with pytest.raises(AggregationShapeError, match="unsupported aggregation shape"):
        reload(text)


def test_a_missing_join_tree_is_rejected() -> None:
    text = saved_shapes()[0]
    graph = keyed_graph()
    edge = TreeEdge(ORDERS_CUSTOMER, "customers", "orders")
    other = JoinTree("customers", ("customers", "orders"), (edge,), graph=graph)
    with pytest.raises(AggregationShapeError, match="not in the tree file"):
        aggregation_shapes_from_json(text, graph, [other])


def test_another_schema_is_rejected() -> None:
    text = edited(lambda data: data.update(schema_name="elsewhere"))
    with pytest.raises(AggregationShapeError, match="for schema 'elsewhere'"):
        reload(text)


def test_a_slot_on_a_repeated_table_is_rejected() -> None:
    def put_slot_on_customers(data: Data) -> None:
        entry = data["shapes"][0]
        entry["agg_slots"] = [
            {"slot_id": "agg1", "table": "customers", "column": "age"}
        ]
        entry["count_items"] = []

    with pytest.raises(AggregationShapeError, match="rows the joins repeat"):
        reload(edited(put_slot_on_customers))


def test_a_shape_that_breaks_the_model_is_rejected() -> None:
    def group_by_a_measure(data: Data) -> None:
        data["shapes"][0]["group_columns"] = [["orders", "billing_amount"]]

    with pytest.raises(AggregationShapeError, match="has role 'measure'"):
        reload(edited(group_by_a_measure))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda data: data.update(shapes={}), "needs a 'shapes' list"),
        (lambda data: data["shapes"][0].pop("tree_key"), "malformed aggregation shape"),
        (lambda data: data["shapes"][0].update(tree_key=[]), "malformed tree_key"),
        (
            lambda data: data["shapes"][0].update(group_columns=[["x"]]),
            "expected \\[table",
        ),
        (
            lambda data: data["shapes"][0].update(agg_slots=[{"table": "t"}]),
            "expected keys",
        ),
        (
            lambda data: data["shapes"][0].update(count_items="orders"),
            "expected a list",
        ),
    ],
)
def test_malformed_entries_are_rejected(change: Change, message: str) -> None:
    with pytest.raises(AggregationShapeError, match=message):
        reload(edited(change))


@pytest.mark.parametrize("text", ["not json", "[]", 5])
def test_bad_text_is_rejected(text: object) -> None:
    with pytest.raises(AggregationShapeError):
        reload(text)  # type: ignore[arg-type]


def test_a_non_shape_cannot_be_saved() -> None:
    slot = AggSlot("agg1", "orders", "billing_amount")
    with pytest.raises(AggregationShapeError, match="not an AggregationShape"):
        aggregation_shapes_to_json([("g1", slot)], schema_name="shop")  # type: ignore
