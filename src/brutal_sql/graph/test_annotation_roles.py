"""Tests for column role overrides in an annotations file (no database)."""

from typing import Any

import pytest

from brutal_sql.graph import (
    ColumnRole,
    EntityAttribute,
    EntityNode,
    Graph,
    GraphError,
)
from brutal_sql.graph.annotation_apply import apply_annotations
from brutal_sql.graph.annotation_roles import with_roles
from brutal_sql.graph.annotations import AnnotationError


def make_orders_graph() -> Graph:
    """Return a one-table graph with default roles set."""
    node = EntityNode(
        "orders",
        [
            EntityAttribute("id", "id", ColumnRole.KEY),
            EntityAttribute("status", "status", ColumnRole.CATEGORY),
            EntityAttribute("note", "note", ColumnRole.CATEGORY),
        ],
    )
    return Graph("shop", [node])


def annotations_with(roles: Any) -> dict[str, Any]:
    return {
        "format_version": 1,
        "schema_name": "shop",
        "tables": {"orders": {"type": "entity", "roles": roles}},
        "edges": {},
    }


def roles_of(graph: Graph) -> dict[str, ColumnRole | None]:
    return {a.name: a.role for a in graph.get_node("orders").attributes}


def test_an_override_changes_the_role() -> None:
    graph = apply_annotations(make_orders_graph(), annotations_with({"note": "text"}))
    assert roles_of(graph) == {
        "id": ColumnRole.KEY,
        "status": ColumnRole.CATEGORY,
        "note": ColumnRole.TEXT,
    }


def test_the_input_graph_is_unchanged() -> None:
    original = make_orders_graph()
    apply_annotations(original, annotations_with({"note": "text"}))
    assert roles_of(original)["note"] is ColumnRole.CATEGORY


def test_a_table_without_roles_keeps_its_defaults() -> None:
    annotations = annotations_with({})
    del annotations["tables"]["orders"]["roles"]
    graph = apply_annotations(make_orders_graph(), annotations)
    assert roles_of(graph) == roles_of(make_orders_graph())


def test_an_unknown_role_names_the_column() -> None:
    with pytest.raises(AnnotationError, match="'orders.note' has invalid role 'blob'"):
        apply_annotations(make_orders_graph(), annotations_with({"note": "blob"}))


def test_an_unknown_column_is_named() -> None:
    with pytest.raises(AnnotationError, match="unknown column 'orders.nope'"):
        apply_annotations(make_orders_graph(), annotations_with({"nope": "text"}))


def test_roles_must_be_a_dict() -> None:
    with pytest.raises(AnnotationError, match="'orders' roles must be a dict"):
        apply_annotations(make_orders_graph(), annotations_with(["note"]))


def test_with_no_roles_returns_the_same_node() -> None:
    node = make_orders_graph().get_node("orders")
    assert with_roles(node, {}) is node


def test_with_roles_rejects_a_value_that_is_not_a_role() -> None:
    node = make_orders_graph().get_node("orders")
    with pytest.raises(GraphError, match="role must be a ColumnRole"):
        with_roles(node, {"note": "text"})  # type: ignore[dict-item]
