"""Definition of done for ANT-45: no generated join tree is always empty.

Every distinct tree of the annotated joins_shop graph (316 shop trees, 4
employee self-join trees, 2 single-table trees) must return at least one row.

On the base seed (conftest.py), 23 trees return no rows. Each is a seed gap,
not a structural bug: the base data has no row for that case. None needed a
generator fix, so the M1.26 counts are unchanged. The coverage rows below are
inserted by this test inside its own transaction and rolled back afterwards,
so the base seed and every existing test that pins its results stay as they
are.

Seed rows added (and the trees they serve):

- customer 4 "Dan", no complaint, with order 13 holding item 103: customer
  ANTI complaints with an INNER or SEMI path through orders, order_items (and
  products), e.g. "customers with no complaint and an order with items".
  Item 103 uses product 1, so product 3 stays unordered for "products ANTI
  order_items".
- Dan's order 14, with no item and no complaint: orders ANTI complaints AND
  ANTI order_items, which order 12 no longer serves once complaint 1002 is
  added.
- customer 5 "Eve" with no order and no complaint: customer ANTI complaints
  AND customer ANTI orders.
- complaint 1002 by Carol (customer 3) about order 12, which has no items:
  orders ANTI order_items reached through a complaint, orders SEMI
  complaints, or customer SEMI complaints, e.g. "complaints about an order
  with no items" and "customers with a complaint and an order with no
  items".

Never skipped: start the database with `docker compose up -d`.
"""

import pytest
from sqlalchemy import Connection

from brutal_sql.conftest import JOINS_SHOP_SCHEMA
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import find_all_join_variants
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph, JoinTree, canonical_key
from brutal_sql.sql import build_join_sql
from brutal_sql.sql.test_join_builder_postgres import shop_connection  # noqa: F401

pytestmark = pytest.mark.postgres

SCHEMA = JOINS_SHOP_SCHEMA
COVERAGE_ROWS = [
    f"INSERT INTO {SCHEMA}.customer VALUES (4, 'Dan', 'ES'), (5, 'Eve', 'IT')",
    f"INSERT INTO {SCHEMA}.orders VALUES (13, 4, '2026-04-01', 25.00),"
    " (14, 4, '2026-04-02', 0.00)",
    f"INSERT INTO {SCHEMA}.order_items VALUES (103, 13, 1, 1)",
    f"INSERT INTO {SCHEMA}.complaints VALUES (1002, 3, 12, '2026-03-20')",
]
BASE_SEED_EMPTY_TREES = 23


def empty_trees(connection: Connection, graph: Graph) -> list[JoinTree]:
    """Return every distinct join tree whose SQL returns no row."""
    return [
        tree
        for tree in find_all_join_variants(graph, 5)
        if not connection.exec_driver_sql(
            build_join_sql(graph, tree) + "\nLIMIT 1"
        ).fetchall()
    ]


def test_every_tree_returns_a_row_with_the_coverage_rows(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = annotated_shop(joins_shop_schema)
    try:
        for statement in COVERAGE_ROWS:
            shop_connection.exec_driver_sql(statement)
        empty = empty_trees(shop_connection, graph)
    finally:
        shop_connection.rollback()
    assert empty == [], [str(canonical_key(tree)) for tree in empty]


def test_the_base_seed_leaves_only_the_listed_seed_gaps(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = annotated_shop(joins_shop_schema)
    empty = empty_trees(shop_connection, graph)
    assert len(empty) == BASE_SEED_EMPTY_TREES
    assert all({"employee", "managers"}.isdisjoint(tree.tables) for tree in empty)


def test_coverage_rows_are_rolled_back(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    test_every_tree_returns_a_row_with_the_coverage_rows(
        joins_shop_schema, shop_connection
    )
    count = shop_connection.exec_driver_sql(
        f"SELECT COUNT(*) FROM {SCHEMA}.customer"
    ).scalar_one()
    assert count == 3
