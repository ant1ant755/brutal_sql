"""Definition of done for ANT-51 on joins_shop, with roles from the database.

Never skipped: start the database with `docker compose up -d`.
"""

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import fetch_schema_graph
from brutal_sql.graph import (
    AggregationShape,
    AggregationShapeError,
    AggSlot,
    TableColumn,
    find_spanning_trees,
)

pytestmark = pytest.mark.postgres


def test_group_by_country_with_a_slot_on_total_amount_builds(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    tree = find_spanning_trees(graph, ["customer", "orders"])[0]
    shape = AggregationShape(
        tree,
        (("customer", "country"),),
        (AggSlot("agg1", "orders", "total_amount"),),
        (),
        graph=graph,
    )
    assert shape.group_columns == (TableColumn("customer", "country"),)
    assert shape.agg_slots[0].placeholder == "{agg1}"


def test_a_slot_on_a_date_is_rejected_on_joins_shop(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    tree = find_spanning_trees(graph, ["customer", "orders"])[0]
    with pytest.raises(
        AggregationShapeError, match="orders.ordered_at has role 'date'"
    ):
        AggregationShape(
            tree, (), (AggSlot("agg1", "orders", "ordered_at"),), (), graph=graph
        )
