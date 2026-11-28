"""Definition of done for ANT-22: the LEFT/ANTI/SEMI rule on joins_shop.

Never skipped: start the database with `docker compose up -d`.
"""

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import fetch_schema_graph
from brutal_sql.graph import TreeEdge, is_tree_edge_outer_eligible

pytestmark = pytest.mark.postgres


@pytest.mark.parametrize(
    "edge_id, parent, child, eligible",
    [
        ("orders_customer_id_fkey", "customer", "orders", True),
        ("order_items_order_id_fkey", "orders", "order_items", True),
        ("complaints_order_id_fkey", "complaints", "orders", True),
        ("order_items_product_id_fkey", "order_items", "products", False),
        ("orders_customer_id_fkey", "orders", "customer", False),
        ("employee_manager_id_fkey", "employee", "managers", True),
        ("employee_manager_id_fkey", "managers", "employee", False),
    ],
)
def test_rule_on_joins_shop(
    joins_shop_schema: ConnectionSettings,
    edge_id: str,
    parent: str,
    child: str,
    eligible: bool,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    tree_edge = TreeEdge(edge_id, parent, child)
    assert is_tree_edge_outer_eligible(graph, tree_edge) is eligible
