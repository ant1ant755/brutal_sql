"""ANT-53 on joins_shop: AGG slots from database roles.

Never skipped: start the database with `docker compose up -d`.
"""

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import fetch_schema_graph
from brutal_sql.graph import (
    TableColumn,
    agg_slot_sets,
    find_spanning_trees,
    measure_columns,
)

pytestmark = pytest.mark.postgres


def test_customer_join_orders_slots_only_total_amount(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    tree = find_spanning_trees(graph, ["customer", "orders"])[0]
    assert measure_columns(graph, tree) == [TableColumn("orders", "total_amount")]
    sets = agg_slot_sets(graph, tree, 2)
    assert [[slot.placeholder for slot in slots] for slots in sets] == [[], ["{agg1}"]]
