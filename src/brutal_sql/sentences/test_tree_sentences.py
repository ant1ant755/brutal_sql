"""Tests for tree_sentences: one sentence per entity root for inner trees."""

import dataclasses
import logging

import pytest

from brutal_sql.graph import Graph, JoinTree, JoinType, TableType, TreeEdge
from brutal_sql.graph.test_schema_graph import make_node
from brutal_sql.sentences import SkeletonSentenceError, tree_sentences

ORDERS_CUSTOMER = "orders_customer_id_fkey"
ORDERS_PRODUCT = "orders_product_id_fkey"
LOGGER_NAME = "brutal_sql.sentences.skeleton"

TABLES = {
    "customer": ["id"],
    "orders": ["id", "customer_id", "product_id"],
    "products": ["id"],
}
SHOP_TYPES = {
    "customer": TableType.ENTITY,
    "orders": TableType.ENTITY,
    "products": TableType.DIMENSION,
}


def make_graph(
    table_types: dict[str, TableType | None],
    verbs: dict[str, tuple[str, str]] | None = None,
) -> Graph:
    """customer <- orders -> products, with the given table types and verbs."""
    nodes = [
        dataclasses.replace(make_node(table, columns), table_type=table_types[table])
        for table, columns in TABLES.items()
    ]
    graph = Graph("shop", nodes)
    keys = [
        ("customer_id", "customer", ("placed by", "placed"), ORDERS_CUSTOMER),
        ("product_id", "products", ("contains", "appears in"), ORDERS_PRODUCT),
    ]
    for column, target, default_verbs, edge_id in keys:
        forward, backward = (verbs or {}).get(edge_id, default_verbs)
        graph.add_foreign_key(
            "orders", column, target, "id", forward, backward, edge_id=edge_id
        )
    return graph


GRAPH = make_graph(SHOP_TYPES)


def tree(root: str, edges: list[TreeEdge], graph: Graph = GRAPH) -> JoinTree:
    tables = [root] + [edge.child_table for edge in edges]
    return JoinTree(root, tuple(tables), tuple(edges), graph=graph)


CUSTOMER_ORDERS = TreeEdge(ORDERS_CUSTOMER, "customer", "orders")
ORDERS_PRODUCTS = TreeEdge(ORDERS_PRODUCT, "orders", "products")


def test_inner_tree_of_two_entities_gives_a_sentence_from_each() -> None:
    assert tree_sentences(GRAPH, tree("customer", [CUSTOMER_ORDERS])) == [
        "customer placed orders.",
        "orders placed by customer.",
    ]


def test_inner_tree_puts_its_own_root_first() -> None:
    edge = TreeEdge(ORDERS_CUSTOMER, "orders", "customer")
    assert tree_sentences(GRAPH, tree("orders", [edge])) == [
        "orders placed by customer.",
        "customer placed orders.",
    ]


def test_dimension_table_is_never_the_subject() -> None:
    assert tree_sentences(GRAPH, tree("orders", [ORDERS_PRODUCTS])) == [
        "orders contains products."
    ]


def test_dimension_root_gives_only_the_entity_rooted_sentence() -> None:
    edge = TreeEdge(ORDERS_PRODUCT, "products", "orders")
    assert tree_sentences(GRAPH, tree("products", [edge])) == [
        "orders contains products."
    ]


def test_three_table_inner_tree_gives_one_sentence_per_entity() -> None:
    sentences = tree_sentences(
        GRAPH, tree("customer", [CUSTOMER_ORDERS, ORDERS_PRODUCTS])
    )
    assert sentences == [
        "customer placed orders contains products.",
        "orders placed by customer and orders contains products.",
    ]


def test_one_entity_table_tree_gives_its_name() -> None:
    assert tree_sentences(GRAPH, tree("customer", [])) == ["customer."]


@pytest.mark.parametrize("join_type", [JoinType.ANTI, JoinType.SEMI])
def test_anti_or_semi_tree_gives_exactly_one_sentence(join_type: JoinType) -> None:
    edge = TreeEdge(ORDERS_CUSTOMER, "customer", "orders", join_type, wrapped=True)
    sentences = tree_sentences(GRAPH, tree("customer", [edge]))
    assert len(sentences) == 1
    assert sentences[0].startswith("customer ")


def test_anti_tree_sentence_is_from_its_own_root() -> None:
    edge = TreeEdge(ORDERS_CUSTOMER, "customer", "orders", JoinType.ANTI, True)
    assert tree_sentences(GRAPH, tree("customer", [edge])) == [
        "customer not placed orders."
    ]


def test_left_tree_gives_one_sentence_from_its_own_root() -> None:
    edge = TreeEdge(ORDERS_CUSTOMER, "customer", "orders", JoinType.LEFT)
    assert tree_sentences(GRAPH, tree("customer", [edge])) == [
        "customer, with orders placed if any."
    ]


def test_one_left_edge_among_inner_edges_gives_one_sentence() -> None:
    left = TreeEdge(ORDERS_PRODUCT, "orders", "products", JoinType.LEFT)
    edge = TreeEdge(ORDERS_CUSTOMER, "orders", "customer")
    assert len(tree_sentences(GRAPH, tree("orders", [edge, left]))) == 1


def test_tree_with_no_entity_table_falls_back_to_its_root_with_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    graph = make_graph({**SHOP_TYPES, "orders": TableType.DIMENSION})
    with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
        sentences = tree_sentences(graph, tree("orders", [ORDERS_PRODUCTS], graph))
    assert sentences == ["orders contains products."]
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "no entity table" in warnings[0].getMessage()
    assert "'orders'" in warnings[0].getMessage()


def test_tables_with_no_type_are_not_entities(
    caplog: pytest.LogCaptureFixture,
) -> None:
    graph = make_graph(dict.fromkeys(TABLES))
    with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
        sentences = tree_sentences(graph, tree("customer", [CUSTOMER_ORDERS], graph))
    assert sentences == ["customer placed orders."]
    assert any("no entity table" in r.getMessage() for r in caplog.records)


def test_entity_tree_logs_no_warning(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
        tree_sentences(GRAPH, tree("customer", [CUSTOMER_ORDERS]))
    assert caplog.records == []


def test_tree_sentences_rejects_a_graph_that_is_not_a_graph() -> None:
    with pytest.raises(SkeletonSentenceError, match="not a Graph"):
        tree_sentences("shop", tree("customer", []))  # type: ignore[arg-type]


def test_tree_sentences_rejects_a_tree_that_is_not_a_join_tree() -> None:
    with pytest.raises(SkeletonSentenceError, match="not a JoinTree"):
        tree_sentences(GRAPH, "customer")  # type: ignore[arg-type]


def test_placeholder_verb_reached_only_after_rerooting_raises() -> None:
    graph = make_graph(SHOP_TYPES, {ORDERS_CUSTOMER: ("TODO", "placed")})
    with pytest.raises(SkeletonSentenceError, match="placeholder"):
        tree_sentences(graph, tree("customer", [CUSTOMER_ORDERS], graph))


def test_tree_sentences_leaves_the_tree_unchanged() -> None:
    original = tree("customer", [CUSTOMER_ORDERS])
    tree_sentences(GRAPH, original)
    assert original.root == "customer"
    assert original.edges == (CUSTOMER_ORDERS,)
