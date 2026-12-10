"""Join rules for derived node edges: outer eligibility and fan-out (no database)."""

import pytest

from brutal_sql.graph import (
    ColumnRole,
    Edge,
    EdgeType,
    EntityAttribute,
    EntityNode,
    Graph,
    JoinTree,
    JoinTreeError,
    JoinType,
    TreeEdge,
    aggregate_item_sets,
    build_derived_node,
    fan_out_safe_item_sets,
    generate_anti_variants,
    generate_derived_nodes,
    generate_left_variants,
    generate_semi_variants,
    is_outer_eligible,
    is_tree_edge_outer_eligible,
    repeated_tables,
)

ORDERS_FK = "orders_customer_fk"
DERIVED_FK = "orders_by_customer(customer_id)->customer(id)"
KEY, MEASURE = ColumnRole.KEY, ColumnRole.MEASURE


def column(name: str, role: ColumnRole) -> EntityAttribute:
    return EntityAttribute(name, name.replace("_", " "), role)


def base_graph() -> Graph:
    """customer(id) <- orders(customer_id NOT NULL, total_amount)."""
    customer = EntityNode("customer", [column("id", KEY)], primary_key=("id",))
    orders = EntityNode(
        "orders",
        [
            column("id", KEY),
            column("customer_id", KEY),
            column("total_amount", MEASURE),
        ],
        primary_key=("id",),
    )
    graph = Graph("shop", [customer, orders])
    graph.add_foreign_key(
        "orders", "customer_id", "customer", "id", "by", "places", edge_id=ORDERS_FK
    )
    return graph


def shop() -> Graph:
    return generate_derived_nodes(base_graph(), 1)


def derived_edge(parent: str) -> TreeEdge:
    child = "customer" if parent == "orders_by_customer" else "orders_by_customer"
    return TreeEdge(DERIVED_FK, parent, child)


def tree(graph: Graph, root: str, *edges: TreeEdge) -> JoinTree:
    tables = (root, *(edge.child_table for edge in edges))
    return JoinTree(root, tables, edges, graph=graph)


def edge_from(graph: Graph, parent: str) -> Edge:
    node = graph.get_node(parent)
    return next(edge for edge in node.edges if edge.edge_id == DERIVED_FK)


def test_customer_to_orders_by_customer_is_outer_eligible() -> None:
    graph = shop()
    assert is_outer_eligible(graph, "customer", edge_from(graph, "customer"))
    assert is_tree_edge_outer_eligible(graph, derived_edge("customer"))


def test_orders_by_customer_to_customer_is_not_outer_eligible() -> None:
    graph = shop()
    edge = edge_from(graph, "orders_by_customer")
    assert not is_outer_eligible(graph, "orders_by_customer", edge)
    assert not is_tree_edge_outer_eligible(graph, derived_edge("orders_by_customer"))


def test_derived_parent_is_never_eligible_even_on_a_nullable_edge() -> None:
    graph = base_graph()
    graph.add_node(build_derived_node(graph, "orders", "customer_id", max_aggs=1))
    forward, backward = graph.add_foreign_key(
        "orders_by_customer",
        "customer_id",
        "customer",
        "id",
        "a",
        "b",
        edge_id=DERIVED_FK,
        nullable=True,
    )
    assert not is_outer_eligible(graph, "orders_by_customer", forward)
    assert is_outer_eligible(graph, "customer", backward)


def test_derived_edge_from_the_wrong_parent_raises() -> None:
    graph = shop()
    with pytest.raises(JoinTreeError):
        is_outer_eligible(graph, "customer", edge_from(graph, "orders_by_customer"))
    with pytest.raises(JoinTreeError):
        is_tree_edge_outer_eligible(graph, TreeEdge(DERIVED_FK, "orders", "customer"))


def test_left_anti_and_semi_variants_keep_customer_only() -> None:
    graph = shop()
    pair = tree(graph, "customer", derived_edge("customer"))
    for generate in (generate_left_variants, generate_anti_variants):
        variants = generate(graph, pair)
        assert [variant.root for variant in variants] == ["customer"]
    semi = generate_semi_variants(graph, pair)
    assert [variant.edges[0].join_type for variant in semi] == [JoinType.SEMI]
    assert [variant.root for variant in semi] == ["customer"]


@pytest.mark.parametrize("root", ["customer", "orders_by_customer"])
def test_customer_join_orders_by_customer_repeats_no_table(root: str) -> None:
    graph = shop()
    assert repeated_tables(graph, tree(graph, root, derived_edge(root))) == []


def test_fan_out_keeps_every_item_set_of_the_one_to_one_pair() -> None:
    graph = shop()
    pair = tree(graph, "customer", derived_edge("customer"))
    safe = fan_out_safe_item_sets(graph, pair, 1)
    assert safe == aggregate_item_sets(graph, pair, 1)
    assert any(slots for slots, _ in safe)


def test_a_fanning_edge_beside_the_derived_edge_still_repeats_both_sides() -> None:
    graph = shop()
    chain = tree(
        graph,
        "customer",
        derived_edge("customer"),
        TreeEdge(ORDERS_FK, "customer", "orders"),
    )
    assert repeated_tables(graph, chain) == ["customer", "orders_by_customer"]


def test_repeated_tables_still_rejects_a_non_tree() -> None:
    with pytest.raises(JoinTreeError):
        repeated_tables(shop(), "customer")


def test_derived_edges_are_forward_from_the_summary() -> None:
    graph = shop()
    edge = edge_from(graph, "orders_by_customer")
    assert (edge.edge_type, edge.nullable) == (EdgeType.FORWARD, False)
