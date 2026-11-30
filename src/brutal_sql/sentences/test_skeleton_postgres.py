"""Definition of done for ANT-65: skeleton sentences on the annotated joins_shop.

Never skipped: start the database with `docker compose up -d`.
"""

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import find_all_join_variants
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph, JoinTree, JoinType, TreeEdge
from brutal_sql.sentences import skeleton_sentence

pytestmark = pytest.mark.postgres

ORDERS_CUSTOMER = "orders_customer_id_fkey"
ITEMS_ORDER = "order_items_order_id_fkey"
COMPLAINTS_ORDER = "complaints_order_id_fkey"
COMPLAINTS_CUSTOMER = "complaints_customer_id_fkey"


@pytest.fixture(scope="module")
def graph(joins_shop_schema: ConnectionSettings) -> Graph:
    return annotated_shop(joins_shop_schema)


def sentence(graph: Graph, root: str, edges: list[TreeEdge]) -> str:
    tables = (root, *(edge.child_table for edge in edges))
    return skeleton_sentence(graph, JoinTree(root, tables, tuple(edges), graph=graph))


def test_dod_sentences_on_joins_shop(graph: Graph) -> None:
    anti = TreeEdge(ORDERS_CUSTOMER, "customer", "orders", JoinType.ANTI, True)
    items = TreeEdge(ITEMS_ORDER, "orders", "order_items")
    assert sentence(graph, "customer", []) == "customer."
    assert sentence(
        graph, "customer", [TreeEdge(ORDERS_CUSTOMER, "customer", "orders")]
    ) == ("customer placed orders.")
    assert sentence(graph, "customer", [anti]) == "customer not placed orders."
    assert sentence(graph, "customer", [anti, items]) == (
        "customer not placed orders contains order items."
    )


def test_branches_on_joins_shop_are_joined_with_and(graph: Graph) -> None:
    edges = [
        TreeEdge(ORDERS_CUSTOMER, "orders", "customer"),
        TreeEdge(COMPLAINTS_ORDER, "orders", "complaints"),
    ]
    assert sentence(graph, "orders", edges) == (
        "orders received complaints and orders placed by customer."
    )


def test_left_edge_whose_child_has_a_branch(graph: Graph) -> None:
    edges = [
        TreeEdge(COMPLAINTS_ORDER, "orders", "complaints", JoinType.LEFT, True),
        TreeEdge(COMPLAINTS_CUSTOMER, "complaints", "customer"),
    ]
    assert sentence(graph, "orders", edges) == (
        "orders, with complaints received if any, complaints filed by customer."
    )


def test_every_tree_gets_a_sentence(graph: Graph) -> None:
    trees = find_all_join_variants(graph, 5)
    sentences = [skeleton_sentence(graph, tree) for tree in trees]
    assert len(sentences) == 322
    assert all(text.strip(" .") and text.endswith(".") for text in sentences)


def test_sentences_are_the_same_across_runs(
    graph: Graph, joins_shop_schema: ConnectionSettings
) -> None:
    rebuilt = annotated_shop(joins_shop_schema)
    first = [
        skeleton_sentence(graph, tree) for tree in find_all_join_variants(graph, 5)
    ]
    second = [
        skeleton_sentence(rebuilt, tree) for tree in find_all_join_variants(rebuilt, 5)
    ]
    assert first == second
