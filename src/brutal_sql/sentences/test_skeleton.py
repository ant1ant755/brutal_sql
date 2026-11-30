"""Tests for the skeleton sentence of a join tree, on a hand-written graph."""

import pytest

from brutal_sql.graph import Graph, JoinTree, JoinType, TreeEdge
from brutal_sql.graph.test_schema_graph import make_node
from brutal_sql.sentences import (
    SentenceTemplateError,
    SkeletonSentenceError,
    skeleton_sentence,
)

ORDERS_CUSTOMER = "orders_customer_id_fkey"
ITEMS_ORDER = "order_items_order_id_fkey"
COMPLAINTS_ORDER = "complaints_order_id_fkey"

TABLE_COLUMNS = {
    "customer": ["id"],
    "orders": ["id", "customer_id"],
    "order_items": ["id", "order_id"],
    "complaints": ["id", "order_id"],
}
FOREIGN_KEYS = [
    ("orders", "customer_id", "customer", "placed by", "placed", ORDERS_CUSTOMER),
    ("order_items", "order_id", "orders", "belongs to", "contains", ITEMS_ORDER),
    ("complaints", "order_id", "orders", "is about", "received", COMPLAINTS_ORDER),
]


def make_graph(verbs: dict[str, tuple[str, str]] | None = None) -> Graph:
    """customer <- orders <- order_items, orders <- complaints, with test verbs.

    verbs overrides (forward, backward) verbs by edge_id.
    """
    graph = Graph("shop", [make_node(t, c) for t, c in TABLE_COLUMNS.items()])
    for source, column, target, forward, backward, edge_id in FOREIGN_KEYS:
        forward, backward = (verbs or {}).get(edge_id, (forward, backward))
        graph.add_foreign_key(
            source, column, target, "id", forward, backward, edge_id=edge_id
        )
    return graph


GRAPH = make_graph()


def tree(root: str, edges: list[TreeEdge], graph: Graph = GRAPH) -> JoinTree:
    tables = [root] + [edge.child_table for edge in edges]
    return JoinTree(root, tuple(tables), tuple(edges), graph=graph)


def wrapped(edge_id: str, parent: str, child: str, join_type: JoinType) -> TreeEdge:
    return TreeEdge(edge_id, parent, child, join_type, wrapped=True)


CUSTOMER_ORDERS = TreeEdge(ORDERS_CUSTOMER, "customer", "orders")
ORDERS_ITEMS = TreeEdge(ITEMS_ORDER, "orders", "order_items")
ORDERS_COMPLAINTS = TreeEdge(COMPLAINTS_ORDER, "orders", "complaints")


def test_one_table_tree_is_the_table_name() -> None:
    assert skeleton_sentence(GRAPH, tree("customer", [])) == "customer."


def test_one_table_name_is_read_with_spaces() -> None:
    assert skeleton_sentence(GRAPH, tree("order_items", [])) == "order items."


def test_inner_edge_uses_the_verb_walked_from_the_parent() -> None:
    assert skeleton_sentence(GRAPH, tree("customer", [CUSTOMER_ORDERS])) == (
        "customer placed orders."
    )


def test_forward_edge_uses_the_forward_verb() -> None:
    edge = TreeEdge(ORDERS_CUSTOMER, "orders", "customer")
    assert skeleton_sentence(GRAPH, tree("orders", [edge])) == (
        "orders placed by customer."
    )


def test_chain_continues_from_the_last_table() -> None:
    sentence = skeleton_sentence(
        GRAPH, tree("customer", [CUSTOMER_ORDERS, ORDERS_ITEMS])
    )
    assert sentence == "customer placed orders contains order items."


def test_branches_from_one_table_are_joined_with_and() -> None:
    edges = [TreeEdge(ORDERS_CUSTOMER, "orders", "customer"), ORDERS_COMPLAINTS]
    assert skeleton_sentence(GRAPH, tree("orders", edges)) == (
        "orders received complaints and orders placed by customer."
    )


def test_anti_branch_is_one_unit_with_its_inner_edges() -> None:
    anti = wrapped(ORDERS_CUSTOMER, "customer", "orders", JoinType.ANTI)
    assert skeleton_sentence(GRAPH, tree("customer", [anti, ORDERS_ITEMS])) == (
        "customer not placed orders contains order items."
    )


def test_semi_branch_uses_the_semi_template() -> None:
    semi = wrapped(ORDERS_CUSTOMER, "customer", "orders", JoinType.SEMI)
    assert skeleton_sentence(GRAPH, tree("customer", [semi])) == (
        "customer who placed orders."
    )


def test_semi_with_a_passive_verb_reads_who_were() -> None:
    graph = make_graph({COMPLAINTS_ORDER: ("caused by", "received")})
    semi = wrapped(COMPLAINTS_ORDER, "complaints", "orders", JoinType.SEMI)
    assert skeleton_sentence(graph, tree("complaints", [semi], graph)) == (
        "complaints who were caused by orders."
    )


def test_left_edge_to_a_leaf_uses_the_left_template() -> None:
    left = TreeEdge(ORDERS_CUSTOMER, "customer", "orders", JoinType.LEFT)
    assert skeleton_sentence(GRAPH, tree("customer", [left])) == (
        "customer, with orders placed if any."
    )


def test_bracketed_left_keeps_the_verb_next_to_its_own_table() -> None:
    left = wrapped(ORDERS_CUSTOMER, "customer", "orders", JoinType.LEFT)
    assert skeleton_sentence(GRAPH, tree("customer", [left, ORDERS_ITEMS])) == (
        "customer, with orders placed if any, orders contains order items."
    )


def test_left_under_left_keeps_each_verb_next_to_its_table() -> None:
    edges = [
        TreeEdge(ORDERS_CUSTOMER, "customer", "orders", JoinType.LEFT),
        TreeEdge(COMPLAINTS_ORDER, "orders", "complaints", JoinType.LEFT),
    ]
    assert skeleton_sentence(GRAPH, tree("customer", edges)) == (
        "customer, with orders placed if any, "
        "orders, with complaints received if any."
    )


def test_edge_order_in_the_tree_does_not_change_the_sentence() -> None:
    edges = [TreeEdge(ORDERS_CUSTOMER, "orders", "customer"), ORDERS_COMPLAINTS]
    first = skeleton_sentence(GRAPH, tree("orders", edges))
    second = skeleton_sentence(GRAPH, tree("orders", list(reversed(edges))))
    assert first == second


def test_same_tree_gives_the_same_sentence_on_a_rebuilt_graph() -> None:
    edges = [CUSTOMER_ORDERS, ORDERS_ITEMS, ORDERS_COMPLAINTS]
    first = skeleton_sentence(GRAPH, tree("customer", edges))
    graph = make_graph()
    assert skeleton_sentence(graph, tree("customer", edges, graph)) == first


@pytest.mark.parametrize("placeholder", ["TODO", "references", "referenced by"])
def test_placeholder_verb_raises(placeholder: str) -> None:
    graph = make_graph({ORDERS_CUSTOMER: ("placed by", placeholder)})
    with pytest.raises(SkeletonSentenceError, match="orders_customer_id_fkey"):
        skeleton_sentence(graph, tree("customer", [CUSTOMER_ORDERS], graph))


def test_edge_missing_from_graph_raises() -> None:
    other = make_graph()
    other.remove_node("complaints")
    with pytest.raises(SkeletonSentenceError, match="is not in the graph"):
        skeleton_sentence(other, tree("orders", [ORDERS_COMPLAINTS]))


def test_table_missing_from_graph_raises() -> None:
    other = make_graph()
    other.remove_node("orders")
    with pytest.raises(SkeletonSentenceError, match="is not in the graph"):
        skeleton_sentence(other, tree("orders", [ORDERS_COMPLAINTS]))


def test_not_a_tree_raises() -> None:
    with pytest.raises(SkeletonSentenceError, match="not a JoinTree"):
        skeleton_sentence(GRAPH, "customer")  # type: ignore[arg-type]


def test_not_a_graph_raises() -> None:
    with pytest.raises(SkeletonSentenceError, match="not a Graph"):
        skeleton_sentence(None, tree("customer", []))  # type: ignore[arg-type]


def test_skeleton_sentence_error_is_a_sentence_template_error() -> None:
    assert issubclass(SkeletonSentenceError, SentenceTemplateError)
