"""Tests for the canonical key that reads filtering derived nodes as sources."""

import pytest

from brutal_sql.graph import (
    GraphError,
    JoinTree,
    JoinTreeError,
    JoinType,
    canonical_key,
    derived_canonical_key,
    filtering_derived_nodes,
    source_edge_id,
    unique_derived_trees,
)
from brutal_sql.sentences.test_derived_sentences import (
    GRAPH,
    base_shop,
    edge_to,
    one_edge_tree,
)

ORDERS_FK = "orders(customer_id)->customer(id)"


@pytest.mark.parametrize("join_type", [JoinType.ANTI, JoinType.SEMI])
def test_filtering_derived_node_has_its_source_key(join_type: JoinType) -> None:
    derived = one_edge_tree(GRAPH, "orders_by_customer", join_type)
    source = one_edge_tree(GRAPH, "orders", join_type)
    assert derived_canonical_key(GRAPH, derived) == canonical_key(source)
    assert canonical_key(derived) != canonical_key(source)


@pytest.mark.parametrize("join_type", [JoinType.INNER, JoinType.LEFT])
def test_selected_derived_node_keeps_its_own_key(join_type: JoinType) -> None:
    tree = one_edge_tree(GRAPH, "orders_by_customer", join_type)
    assert filtering_derived_nodes(GRAPH, tree) == []
    assert derived_canonical_key(GRAPH, tree) == canonical_key(tree)


def test_derived_node_inside_an_anti_branch_is_read_as_its_source() -> None:
    def tree(child: str) -> JoinTree:
        edges = (
            edge_to(GRAPH, "customer", "orders", JoinType.ANTI),
            edge_to(GRAPH, "orders", child, JoinType.INNER),
        )
        return JoinTree("customer", ("customer", "orders", child), edges, graph=GRAPH)

    derived = tree("order_items_by_order")
    assert filtering_derived_nodes(GRAPH, derived) == ["order_items_by_order"]
    assert derived_canonical_key(GRAPH, derived) == canonical_key(tree("order_items"))


def test_plain_tree_key_is_the_canonical_key() -> None:
    graph = base_shop()
    tree = one_edge_tree(graph, "orders", JoinType.ANTI)
    assert derived_canonical_key(graph, tree) == canonical_key(tree)


def test_source_edge_id_is_the_foreign_key_of_the_source() -> None:
    node = GRAPH.get_node("orders_by_customer__total_amount")
    assert source_edge_id(GRAPH, node) == ORDERS_FK


def test_source_edge_id_rejects_a_plain_table() -> None:
    with pytest.raises(GraphError, match="not a derived node"):
        source_edge_id(GRAPH, GRAPH.get_node("orders"))


def test_unique_derived_trees_keeps_the_source_even_when_it_comes_last() -> None:
    derived = one_edge_tree(GRAPH, "orders_by_customer", JoinType.ANTI)
    slotted = one_edge_tree(GRAPH, "orders_by_customer__total_amount", JoinType.ANTI)
    source = one_edge_tree(GRAPH, "orders", JoinType.ANTI)
    assert unique_derived_trees(GRAPH, [derived, slotted, source]) == [source]


def test_unique_derived_trees_keeps_the_first_of_mapped_trees_only() -> None:
    derived = one_edge_tree(GRAPH, "orders_by_customer", JoinType.SEMI)
    slotted = one_edge_tree(GRAPH, "orders_by_customer__total_amount", JoinType.SEMI)
    assert unique_derived_trees(GRAPH, [derived, slotted]) == [derived]


def test_unique_derived_trees_keeps_selected_derived_nodes() -> None:
    trees = [
        one_edge_tree(GRAPH, "orders", JoinType.LEFT),
        one_edge_tree(GRAPH, "orders_by_customer", JoinType.LEFT),
        one_edge_tree(GRAPH, "orders_by_customer"),
    ]
    assert unique_derived_trees(GRAPH, trees) == trees


@pytest.mark.parametrize("tree", [None, "customer"])
def test_key_rejects_a_tree_that_is_not_a_join_tree(tree: object) -> None:
    with pytest.raises(JoinTreeError, match="not a JoinTree"):
        derived_canonical_key(GRAPH, tree)
    with pytest.raises(JoinTreeError, match="not a JoinTree"):
        unique_derived_trees(GRAPH, [tree])


def test_key_rejects_a_graph_that_is_not_a_graph() -> None:
    tree = one_edge_tree(GRAPH, "orders_by_customer", JoinType.ANTI)
    with pytest.raises(JoinTreeError, match="not a Graph"):
        derived_canonical_key("shop", tree)
