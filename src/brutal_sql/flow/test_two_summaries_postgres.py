"""Definition of done for ANT-84 on joins_shop: pattern 5, two summaries per customer.

"Order count and complaint count per customer". Joining orders and complaints
directly repeats each order once per complaint, so both counts multiply. Two
summaries (orders_by_customer, complaints_by_customer) joined to customer give
the right numbers.

Seed step: joins_shop has no customer with several orders and several
complaints, and its rows are pinned by many exact-count tests. The fixture
below adds rows inside one connection's transaction and rolls them back, so
other tests never see them. Never skipped: start the database with
`docker compose up -d`.
"""

from typing import Iterator

import pytest
from sqlalchemy import Connection

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import find_all_join_variants
from brutal_sql.flow.test_derived_join_trees_postgres import extended_shop
from brutal_sql.flow.test_join_subsets_postgres import shop_without_employee
from brutal_sql.graph import JoinTree, JoinType
from brutal_sql.sql import build_join_sql
from brutal_sql.sql.test_join_builder_postgres import open_connection

pytestmark = pytest.mark.postgres

TRIO = ("complaints_by_customer", "customer", "orders_by_customer")
DIRECT = ("complaints", "customer", "orders")
CUSTOMER_KEYS = {"complaints_customer_id_fkey", "orders_customer_id_fkey"}

SEED_ROWS = [
    "INSERT INTO joins_shop.orders VALUES (13, 1, '2026-04-01', 3.00)",
    """INSERT INTO joins_shop.complaints VALUES
        (1002, 1, 11, '2026-02-12'), (1003, 3, 12, '2026-03-16')""",
]

COUNTS_PER_CUSTOMER = """
SELECT customer.id, orders_count.n, complaints_count.n
FROM joins_shop.customer AS customer
JOIN (SELECT customer_id, COUNT(id) AS n FROM joins_shop.orders
      GROUP BY customer_id) AS orders_count
  ON orders_count.customer_id = customer.id
JOIN (SELECT customer_id, COUNT(id) AS n FROM joins_shop.complaints
      GROUP BY customer_id) AS complaints_count
  ON complaints_count.customer_id = customer.id
"""

CUSTOMERS_WITH_SEVERAL_OF_BOTH = """
SELECT customer.id FROM joins_shop.customer AS customer
WHERE (SELECT COUNT(*) FROM joins_shop.orders
       WHERE orders.customer_id = customer.id) >= 2
  AND (SELECT COUNT(*) FROM joins_shop.complaints
       WHERE complaints.customer_id = customer.id) >= 2
"""

DIRECT_SELECT = (
    'SELECT "customer"."id", COUNT(*), COUNT("orders"."id"), '
    'COUNT("complaints"."id")'
)

CORRECT_COUNTS = {1: (3, 2), 3: (1, 1)}


@pytest.fixture
def two_summaries_connection(
    joins_shop_schema: ConnectionSettings,
) -> Iterator[Connection]:
    """A joins_shop connection with the seed rows added; rolled back afterwards.

    Alice (1) gets order 13 and complaint 1002: 3 orders and 2 complaints.
    Carol (3) gets complaint 1003: 1 order and 1 complaint.
    """
    with open_connection(joins_shop_schema) as connection:
        for statement in SEED_ROWS:
            connection.exec_driver_sql(statement)
        yield connection
        connection.rollback()


def all_inner(tree: JoinTree) -> bool:
    """True when every edge of tree is an INNER join."""
    return all(edge.join_type is JoinType.INNER for edge in tree.edges)


def inner_trees_on(trees: list[JoinTree], tables: tuple[str, ...]) -> list[JoinTree]:
    """The all-INNER trees whose sorted tables equal tables."""
    return [t for t in trees if tuple(sorted(t.tables)) == tables and all_inner(t)]


def summaries_trees(settings: ConnectionSettings, cap: int = 2) -> list[JoinTree]:
    """The generated all-INNER trees on customer and its two summaries."""
    trees = find_all_join_variants(extended_shop(settings), 3, max_derived_per_tree=cap)
    return inner_trees_on(trees, TRIO)


def direct_tree(settings: ConnectionSettings) -> JoinTree:
    """The generated tree joining orders and complaints to customer directly."""
    trees = find_all_join_variants(shop_without_employee(settings), 3)
    direct = inner_trees_on(trees, DIRECT)
    return next(t for t in direct if {e.edge_id for e in t.edges} == CUSTOMER_KEYS)


def summary_counts(connection: Connection, sql: str) -> dict[int, tuple[int, int]]:
    """Run the summaries tree's SQL; map customer id to (orders, complaints)."""
    result = connection.exec_driver_sql(sql)
    names = list(result.keys())
    wanted = [names.index(n) for n in ("id", "count_orders", "count_complaints")]
    rows = [tuple(row[i] for i in wanted) for row in result.fetchall()]
    return {row[0]: (row[1], row[2]) for row in rows}


def direct_counts(
    settings: ConnectionSettings, connection: Connection
) -> dict[int, tuple[int, ...]]:
    """COUNT(*), COUNT(orders), COUNT(complaints) per customer over the direct join."""
    graph = shop_without_employee(settings)
    joins = build_join_sql(graph, direct_tree(settings)).split("\n")[1:]
    sql = "\n".join([DIRECT_SELECT, *joins, 'GROUP BY "customer"."id"'])
    rows = connection.exec_driver_sql(sql).fetchall()
    return {row[0]: tuple(row[1:]) for row in rows}


def test_the_seed_step_gives_a_customer_several_orders_and_complaints(
    two_summaries_connection: Connection,
) -> None:
    rows = two_summaries_connection.exec_driver_sql(CUSTOMERS_WITH_SEVERAL_OF_BOTH)
    assert rows.fetchall() == [(1,)]


def test_without_the_seed_step_no_customer_has_several_of_both(
    joins_shop_schema: ConnectionSettings,
) -> None:
    with open_connection(joins_shop_schema) as connection:
        rows = connection.exec_driver_sql(CUSTOMERS_WITH_SEVERAL_OF_BOTH).fetchall()
    assert rows == []


def test_customer_with_two_summaries_is_among_the_generated_trees(
    joins_shop_schema: ConnectionSettings,
) -> None:
    trees = summaries_trees(joins_shop_schema)
    assert len(trees) == 1
    pairs = {frozenset((e.parent_table, e.child_table)) for e in trees[0].edges}
    assert pairs == {
        frozenset(("customer", "orders_by_customer")),
        frozenset(("customer", "complaints_by_customer")),
    }


def test_two_summaries_are_not_generated_with_a_cap_of_one(
    joins_shop_schema: ConnectionSettings,
) -> None:
    assert summaries_trees(joins_shop_schema, cap=1) == []


def test_two_summaries_match_a_hand_written_query_with_two_group_bys(
    joins_shop_schema: ConnectionSettings, two_summaries_connection: Connection
) -> None:
    graph = extended_shop(joins_shop_schema)
    sql = build_join_sql(graph, summaries_trees(joins_shop_schema)[0])
    generated = summary_counts(two_summaries_connection, sql)
    expected = two_summaries_connection.exec_driver_sql(COUNTS_PER_CUSTOMER)
    assert generated == {row[0]: (row[1], row[2]) for row in expected.fetchall()}
    assert generated == CORRECT_COUNTS


def test_the_direct_join_multiplies_the_counts(
    joins_shop_schema: ConnectionSettings, two_summaries_connection: Connection
) -> None:
    counts = direct_counts(joins_shop_schema, two_summaries_connection)
    assert counts == {1: (6, 6, 6), 3: (1, 1, 1)}
    assert counts[1][1:] != CORRECT_COUNTS[1]
