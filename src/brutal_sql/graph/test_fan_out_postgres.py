"""Definition of done for ANT-55 on joins_shop.

Never skipped: start the database with `docker compose up -d`.
"""

from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import fetch_schema_graph, find_all_join_variants
from brutal_sql.graph import (
    fan_out_safe_item_sets,
    find_spanning_trees,
    repeated_tables,
)

pytestmark = pytest.mark.postgres


@pytest.mark.parametrize(
    ("tables", "expected"),
    [
        # The ticket lists "none" here; by its own rule customer is repeated,
        # since Alice has two orders. Only orders has a measure, and it is safe.
        (["orders", "customer"], ["customer"]),
        (["orders", "order_items"], ["orders"]),
        (["customer", "orders", "order_items"], ["customer", "orders"]),
    ],
)
def test_the_ticket_examples(
    joins_shop_schema: ConnectionSettings, tables: list[str], expected: list[str]
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    for tree in find_spanning_trees(graph, tables):
        assert repeated_tables(graph, tree) == expected


def test_no_safe_shape_has_a_slot_on_a_repeated_table(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    for tree in find_all_join_variants(graph, 3):
        repeated = set(repeated_tables(graph, tree))
        for slots, _ in fan_out_safe_item_sets(graph, tree, 2):
            assert not {slot.table for slot in slots} & repeated


def test_sum_over_repeated_order_rows_is_wrong(
    joins_shop_schema: ConnectionSettings,
) -> None:
    joined = """SELECT SUM(o.total_amount) FROM joins_shop.orders o
        JOIN joins_shop.order_items i ON i.order_id = o.id WHERE o.id = 10"""
    true = "SELECT total_amount FROM joins_shop.orders WHERE id = 10"
    engine = create_engine(joins_shop_schema.to_sqlalchemy_url())
    try:
        with engine.connect() as connection:
            joined_total = connection.execute(text(joined)).scalar_one()
            true_total = connection.execute(text(true)).scalar_one()
    finally:
        engine.dispose()
    assert true_total == Decimal("7.00")
    assert joined_total == Decimal("14.00") != true_total


def test_customer_rows_repeat_once_per_order(
    joins_shop_schema: ConnectionSettings,
) -> None:
    sql = """SELECT COUNT(*) FROM joins_shop.orders o
        JOIN joins_shop.customer c ON c.id = o.customer_id WHERE c.id = 1"""
    engine = create_engine(joins_shop_schema.to_sqlalchemy_url())
    try:
        with engine.connect() as connection:
            assert connection.execute(text(sql)).scalar_one() == 2
    finally:
        engine.dispose()
