"""Definition of done for ANT-20: self-join trees through the mirror on joins_shop.

Never skipped: start the database with `docker compose up -d`.
"""

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import fetch_schema_graph
from brutal_sql.graph import (
    RowFilter,
    find_connected_table_sets,
    find_spanning_trees,
    physical_table_for,
)

pytestmark = pytest.mark.postgres


def test_employee_self_key_gives_one_tree_with_managers(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    trees = find_spanning_trees(graph, ["employee", "managers"])
    assert len(trees) == 1
    edge = trees[0].edges[0]
    assert (edge.edge_id, edge.parent_table, edge.child_table) == (
        "employee_manager_id_fkey",
        "employee",
        "managers",
    )
    pairs = [
        tables for tables in find_connected_table_sets(graph, 2) if "managers" in tables
    ]
    assert pairs == [("managers",), ("employee", "managers")]


def test_mirror_node_exposes_its_physical_table_and_mapping(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    source = graph.get_node("managers").mirror_of
    assert source is not None
    assert source.physical_table == "employee"
    assert set(source.column_mapping) == {("id", "id"), ("name", "name")}
    assert source.row_filter is RowFilter.ONLY_REFERENCED_ROWS
    assert physical_table_for(graph, "managers") == "employee"
