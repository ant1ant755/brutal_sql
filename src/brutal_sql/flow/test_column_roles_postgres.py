"""Definition of done for ANT-50: column roles on joins_shop.

Never skipped: start the database with `docker compose up -d`.
"""

import json
from typing import Any

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.errors import ProcessingError
from brutal_sql.flow import build_annotated_graph, fetch_schema_graph
from brutal_sql.flow.test_golden_count_postgres import ANNOTATIONS_FILE
from brutal_sql.graph import ColumnRole, Graph
from brutal_sql.graph.serialization import graph_from_json, graph_to_json

pytestmark = pytest.mark.postgres


def role_of(graph: Graph, table: str, column: str) -> ColumnRole | None:
    node = graph.get_node(table)
    return next(a.role for a in node.attributes if a.name == column)


def shop_annotations(roles: dict[str, Any]) -> dict[str, Any]:
    """Return the checked-in joins_shop annotations with roles for orders."""
    annotations = json.loads(ANNOTATIONS_FILE.read_text())
    annotations["tables"]["orders"]["roles"] = roles
    return annotations


@pytest.mark.parametrize(
    ("table", "column", "role"),
    [
        ("orders", "total_amount", ColumnRole.MEASURE),
        ("orders", "ordered_at", ColumnRole.DATE),
        ("orders", "customer_id", ColumnRole.KEY),
        ("products", "category", ColumnRole.CATEGORY),
        ("customer", "name", ColumnRole.CATEGORY),
        ("orders", "id", ColumnRole.KEY),
        ("order_items", "quantity", ColumnRole.MEASURE),
        ("managers", "id", ColumnRole.KEY),
        ("managers", "name", ColumnRole.CATEGORY),
    ],
)
def test_default_roles_on_joins_shop(
    joins_shop_schema: ConnectionSettings, table: str, column: str, role: ColumnRole
) -> None:
    assert role_of(fetch_schema_graph(joins_shop_schema), table, column) is role


def test_every_column_has_a_role(joins_shop_schema: ConnectionSettings) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    assert all(a.role is not None for node in graph.nodes for a in node.attributes)


def test_an_override_in_the_annotations_file_changes_the_role(
    joins_shop_schema: ConnectionSettings,
) -> None:
    annotations = shop_annotations({"total_amount": "category", "ordered_at": "text"})
    graph = build_annotated_graph(joins_shop_schema, annotations)
    assert role_of(graph, "orders", "total_amount") is ColumnRole.CATEGORY
    assert role_of(graph, "orders", "ordered_at") is ColumnRole.TEXT
    assert role_of(graph, "orders", "customer_id") is ColumnRole.KEY


def test_an_unknown_role_is_rejected_naming_the_column(
    joins_shop_schema: ConnectionSettings,
) -> None:
    annotations = shop_annotations({"total_amount": "money"})
    with pytest.raises(ProcessingError, match="'orders.total_amount' has invalid role"):
        build_annotated_graph(joins_shop_schema, annotations)


def test_graph_json_round_trip_keeps_roles(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    restored = graph_from_json(graph_to_json(graph))
    for node in graph.nodes:
        assert [a.role for a in restored.get_node(node.name).attributes] == [
            a.role for a in node.attributes
        ]
