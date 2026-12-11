"""Definition of done for ANT-83 on joins_shop: derived nodes written as subqueries.

Uses the ANT-82 graph: the e-commerce tables of joins_shop (employee and its
mirror left out) extended with their derived nodes for max_aggs=1. Never
skipped: start the database with `docker compose up -d`.
"""

import time

import pytest
from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError

from brutal_sql.db import mask_credentials
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.errors import SanitizedDriverError
from brutal_sql.flow import find_all_join_variants
from brutal_sql.flow.test_derived_join_trees_postgres import extended_shop
from brutal_sql.flow.test_every_tree_runs_postgres import TreeRunError
from brutal_sql.graph import Graph, JoinTree, JoinType, canonical_key, has_derived_node
from brutal_sql.sql import build_derived_select, build_join_sql, fill_agg_slots
from brutal_sql.sql.aggregation_builder import SLOT_PATTERN
from brutal_sql.sql.test_derived_join_sql import customer_summary_tree
from brutal_sql.sql.test_join_builder_postgres import shop_connection  # noqa: F401

pytestmark = pytest.mark.postgres

TICKET_EXAMPLE = """
JOIN (SELECT orders.customer_id,
             COUNT(DISTINCT orders.id) AS count_orders
      FROM joins_shop.orders AS orders
      WHERE orders.customer_id IS NOT NULL
      GROUP BY orders.customer_id) AS orders_by_customer
  ON orders_by_customer.customer_id = customer.id
"""


def unquoted(sql: str) -> str:
    """Return sql without double quotes and with whitespace collapsed."""
    return " ".join(sql.replace('"', "").split())


def filled_sql(graph: Graph, tree: JoinTree) -> tuple[str, bool]:
    """Return the tree's SQL with every {aggN} slot filled with SUM, and LIMIT 1.

    The flag is True when the SQL had at least one slot to fill.
    """
    sql = build_join_sql(graph, tree)
    slots = set(SLOT_PATTERN.findall(sql))
    filled = fill_agg_slots(sql, {slot: "SUM" for slot in slots})
    return filled + "\nLIMIT 1", bool(slots)


def tree_label(tree: JoinTree) -> str:
    """Return "join tree <canonical key>" for error messages."""
    return f"join tree {canonical_key(tree)}"


def run_sql(
    connection: Connection, settings: ConnectionSettings, label: str, sql: str
) -> list[tuple]:
    """Run sql and return its rows; raise TreeRunError naming label if it fails.

    The driver's message has credentials masked and the raw error is not chained.
    """
    try:
        return [tuple(row) for row in connection.exec_driver_sql(sql).fetchall()]
    except DBAPIError as error:
        reason = mask_credentials(str(error.orig), settings)
        cause = SanitizedDriverError(f"{type(error).__name__}: {reason}")
        raise TreeRunError(f"{label} failed: {reason}\n{sql}") from cause


def test_customer_join_orders_by_customer_gives_the_ticket_example(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = extended_shop(joins_shop_schema)
    lines = build_join_sql(graph, customer_summary_tree(graph)).split("\n")
    assert lines[1] == 'FROM "joins_shop"."customer" AS "customer"'
    assert unquoted(lines[2]) == unquoted(TICKET_EXAMPLE)


def test_every_tree_with_derived_nodes_runs_with_slots_filled_with_sum(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = extended_shop(joins_shop_schema)
    trees = [t for t in find_all_join_variants(graph, 5) if has_derived_node(graph, t)]
    started, with_slots = time.monotonic(), 0
    for tree in trees:
        sql, had_slots = filled_sql(graph, tree)
        run_sql(shop_connection, joins_shop_schema, tree_label(tree), sql)
        with_slots += had_slots
    print(f"{len(trees)} derived trees ran in {time.monotonic() - started:.1f}s")
    assert len(trees) == 10_284
    assert 0 < with_slots < len(trees)


def test_customer_anti_orders_by_customer_returns_the_customer_with_no_orders(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = extended_shop(joins_shop_schema)
    tree = customer_summary_tree(graph, JoinType.ANTI)
    keys = {canonical_key(variant) for variant in find_all_join_variants(graph, 2)}
    assert canonical_key(tree) in keys
    sql = build_join_sql(graph, tree)
    rows = run_sql(shop_connection, joins_shop_schema, tree_label(tree), sql)
    assert rows == [(2, "Bob", "FR")]


def test_customer_join_orders_by_customer_counts_each_customers_orders(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = extended_shop(joins_shop_schema)
    tree = customer_summary_tree(graph)
    sql = build_join_sql(graph, tree)
    rows = run_sql(shop_connection, joins_shop_schema, tree_label(tree), sql)
    counts = {row[0]: (row[-2], row[-1]) for row in rows}
    assert counts == {1: (1, 2), 3: (3, 1)}


def test_a_summary_leaves_out_rows_with_a_null_key(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = extended_shop(joins_shop_schema)
    source = graph.get_node("complaints_by_order").derived_from
    select = build_derived_select(joins_shop_schema.schema_name, source)
    label = "complaints_by_order"
    assert run_sql(shop_connection, joins_shop_schema, label, select) == [(10, 1)]
    without_filter = select.replace('WHERE "complaints"."order_id" IS NOT NULL ', "")
    rows = run_sql(shop_connection, joins_shop_schema, label, without_filter)
    assert sorted(rows, key=str) == [(10, 1), (None, 1)]
