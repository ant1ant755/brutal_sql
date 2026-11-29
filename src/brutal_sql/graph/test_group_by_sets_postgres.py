"""Definition of done for ANT-52 on joins_shop.

Never skipped: start the database with `docker compose up -d`.
"""

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import fetch_schema_graph, find_all_join_trees
from brutal_sql.graph import (
    ColumnRole,
    TableColumn,
    find_spanning_trees,
    group_by_sets,
)
from brutal_sql.graph.join_variants import reroot_tree

pytestmark = pytest.mark.postgres

CUSTOMER_ID = TableColumn("customer", "id")
ORDERS_CUSTOMER_ID = TableColumn("orders", "customer_id")


def test_customer_join_orders_keeps_only_customer_id(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    tree = find_spanning_trees(graph, ["customer", "orders"])[0]
    sets = group_by_sets(graph, tree, 3)
    used = {column for group in sets for column in group}
    assert CUSTOMER_ID in used
    assert ORDERS_CUSTOMER_ID not in used


def test_the_self_join_keeps_managers_id_over_manager_id(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    for root in ("employee", "managers"):
        tree = reroot_tree(
            graph, find_spanning_trees(graph, ["employee", "managers"])[0], root
        )
        used = {column for group in group_by_sets(graph, tree, 1) for column in group}
        assert TableColumn("managers", "id") in used
        assert TableColumn("employee", "manager_id") not in used


def test_no_set_holds_a_text_or_measure_column(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    roles = {
        TableColumn(node.name, attribute.name): attribute.role
        for node in graph.nodes
        for attribute in node.attributes
    }
    for tree in find_all_join_trees(graph, 3):
        for group in group_by_sets(graph, tree, 2):
            assert all(
                roles[column] not in (ColumnRole.TEXT, ColumnRole.MEASURE)
                for column in group
            )
