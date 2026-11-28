"""Tests for saving and loading join trees as JSON (no database)."""

import json
from collections.abc import Callable
from typing import Any

import pytest

from brutal_sql.graph import (
    Graph,
    JoinTree,
    JoinTreeError,
    find_spanning_trees,
    generate_anti_variants,
    generate_left_variants,
    join_trees_from_json,
    join_trees_to_json,
)
from brutal_sql.graph.test_join_tree import make_graph
from brutal_sql.graph.test_schema_graph import make_unlinked_graph


@pytest.fixture
def graph() -> Graph:
    return make_graph()


def sample_trees(graph: Graph) -> list[JoinTree]:
    """Inner, LEFT (nested and bracketed) and ANTI trees of the shop graph."""
    tree = find_spanning_trees(graph, ["customers", "orders", "order_items"])[0]
    return [
        tree,
        *generate_left_variants(graph, tree, nested_left=True, bracketed_left=True),
        *generate_anti_variants(graph, tree),
        JoinTree("products", ("products",), (), graph=graph),
    ]


def test_round_trip_gives_equal_trees(graph: Graph) -> None:
    trees = sample_trees(graph)
    text = join_trees_to_json(trees, schema_name=graph.schema_name)
    assert join_trees_from_json(text, graph) == trees


def test_json_holds_version_schema_and_every_edge_field(graph: Graph) -> None:
    trees = sample_trees(graph)
    data = json.loads(join_trees_to_json(trees, schema_name="shop"))
    assert data["format_version"] == 1
    assert data["schema_name"] == "shop"
    edge = data["trees"][0]["edges"][0]
    assert set(edge) == {
        "edge_id",
        "parent_table",
        "child_table",
        "join_type",
        "wrapped",
    }
    assert any(e["wrapped"] for t in data["trees"] for e in t["edges"])


def test_same_trees_always_give_the_same_text(graph: Graph) -> None:
    first = join_trees_to_json(sample_trees(graph), schema_name="shop")
    second = join_trees_to_json(sample_trees(graph), schema_name="shop")
    assert first == second


def test_no_trees_round_trip(graph: Graph) -> None:
    assert join_trees_from_json(join_trees_to_json([], schema_name="shop"), graph) == []


def test_unknown_version_raises(graph: Graph) -> None:
    data = json.loads(join_trees_to_json(sample_trees(graph), schema_name="shop"))
    data["format_version"] = 2
    with pytest.raises(JoinTreeError, match="unsupported join tree format 2"):
        join_trees_from_json(json.dumps(data), graph)


def test_edge_id_not_in_the_graph_raises(graph: Graph) -> None:
    text = join_trees_to_json(sample_trees(graph), schema_name="shop")
    with pytest.raises(JoinTreeError, match="unknown edge_id"):
        join_trees_from_json(text, make_unlinked_graph())


def test_other_schema_raises(graph: Graph) -> None:
    text = join_trees_to_json(sample_trees(graph), schema_name="warehouse")
    with pytest.raises(JoinTreeError, match="for schema 'warehouse'"):
        join_trees_from_json(text, graph)


def test_invalid_json_raises(graph: Graph) -> None:
    with pytest.raises(JoinTreeError, match="invalid join tree JSON"):
        join_trees_from_json("{not json", graph)


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda d: d["trees"][0]["edges"][0].update(join_type="cross"), "join_type"),
        (
            lambda d: d["trees"][0]["edges"][0].pop("wrapped"),
            "malformed join tree edge",
        ),
        (lambda d: d["trees"][0].pop("root"), "malformed join tree entry"),
        (lambda d: d.update(trees="none"), "'trees' list"),
    ],
)
def test_malformed_entries_raise(
    graph: Graph, change: Callable[[dict[str, Any]], object], message: str
) -> None:
    data = json.loads(join_trees_to_json(sample_trees(graph), schema_name="shop"))
    change(data)
    with pytest.raises(JoinTreeError, match=message):
        join_trees_from_json(json.dumps(data), graph)


def test_non_tree_is_rejected_when_writing() -> None:
    with pytest.raises(JoinTreeError, match="not a JoinTree"):
        join_trees_to_json(["orders"], schema_name="shop")  # type: ignore[list-item]
