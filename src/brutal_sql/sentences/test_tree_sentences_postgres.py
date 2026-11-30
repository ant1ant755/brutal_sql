"""Definition of done for ANT-66: tree_sentences on the annotated joins_shop.

Never skipped: start the database with `docker compose up -d`.
"""

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph, JoinTree, JoinType, TreeEdge
from brutal_sql.sentences import tree_sentences

pytestmark = pytest.mark.postgres

ORDERS_CUSTOMER = "orders_customer_id_fkey"
ITEMS_ORDER = "order_items_order_id_fkey"
ITEMS_PRODUCT = "order_items_product_id_fkey"


@pytest.fixture(scope="module")
def graph(joins_shop_schema: ConnectionSettings) -> Graph:
    return annotated_shop(joins_shop_schema)


def sentences(graph: Graph, root: str, edges: list[TreeEdge]) -> list[str]:
    tables = (root, *(edge.child_table for edge in edges))
    return tree_sentences(graph, JoinTree(root, tables, tuple(edges), graph=graph))


def test_customer_inner_orders_gives_a_sentence_from_each_side(graph: Graph) -> None:
    edge = TreeEdge(ORDERS_CUSTOMER, "customer", "orders")
    assert sentences(graph, "customer", [edge]) == [
        "customer placed orders.",
        "orders placed by customer.",
    ]


def test_products_dimension_is_never_the_subject(graph: Graph) -> None:
    edges = [
        TreeEdge(ITEMS_ORDER, "orders", "order_items"),
        TreeEdge(ITEMS_PRODUCT, "order_items", "products"),
    ]
    assert sentences(graph, "orders", edges) == [
        "orders contains order items is for products.",
        "order items belongs to orders and order items is for products.",
    ]


def test_customer_anti_orders_gives_exactly_one_sentence(graph: Graph) -> None:
    edge = TreeEdge(ORDERS_CUSTOMER, "customer", "orders", JoinType.ANTI, True)
    assert sentences(graph, "customer", [edge]) == ["customer not placed orders."]
