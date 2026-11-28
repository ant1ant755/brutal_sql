"""Definition of done for ANT-19: a foreign key loop gives one tree per way to break it.

In joins_shop, complaints links to customer and orders, and orders links to
customer, so {customer, orders, complaints} is a loop of three foreign keys.
Never skipped: start the database with `docker compose up -d`.
"""

from collections.abc import Iterable

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.test_join_subsets_postgres import shop_without_employee
from brutal_sql.graph import JoinTree, find_spanning_trees

pytestmark = pytest.mark.postgres

CUSTOMER_ORDERS = "orders_customer_id_fkey"
ORDERS_COMPLAINTS = "complaints_order_id_fkey"
CUSTOMER_COMPLAINTS = "complaints_customer_id_fkey"
LOOP = ["customer", "orders", "complaints"]


def edge_sets(trees: Iterable[JoinTree]) -> set[frozenset[str]]:
    """Return each tree as the set of edge_ids it uses, ignoring root and order."""
    return {frozenset(edge.edge_id for edge in tree.edges) for tree in trees}


def test_edge_sets_of_no_trees_is_empty() -> None:
    assert edge_sets([]) == set()


def test_loop_of_three_gives_three_trees_with_different_edge_pairs(
    joins_shop_schema: ConnectionSettings,
) -> None:
    trees = find_spanning_trees(shop_without_employee(joins_shop_schema), LOOP)
    assert len(trees) == 3
    assert edge_sets(trees) == {
        frozenset({CUSTOMER_ORDERS, ORDERS_COMPLAINTS}),
        frozenset({CUSTOMER_ORDERS, CUSTOMER_COMPLAINTS}),
        frozenset({ORDERS_COMPLAINTS, CUSTOMER_COMPLAINTS}),
    }


def test_no_tree_uses_all_three_edges_of_the_loop(
    joins_shop_schema: ConnectionSettings,
) -> None:
    trees = find_spanning_trees(shop_without_employee(joins_shop_schema), LOOP)
    all_three = frozenset({CUSTOMER_ORDERS, ORDERS_COMPLAINTS, CUSTOMER_COMPLAINTS})
    assert all(len(tree.edges) == 2 for tree in trees)
    assert all_three not in edge_sets(trees)


def test_four_tables_around_the_loop_give_three_trees(
    joins_shop_schema: ConnectionSettings,
) -> None:
    tables = ["customer", "orders", "order_items", "complaints"]
    trees = find_spanning_trees(shop_without_employee(joins_shop_schema), tables)
    assert len(trees) == 3
    # order_items only links to orders, so every tree keeps that edge.
    assert all("order_items_order_id_fkey" in ids for ids in edge_sets(trees))
    assert len(edge_sets(trees)) == 3
