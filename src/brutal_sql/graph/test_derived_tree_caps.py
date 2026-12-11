"""Unit tests for the derived node caps on a table set (no database)."""

import pytest

from brutal_sql.graph import (
    DEFAULT_MAX_DERIVED_PER_TREE,
    ColumnRole,
    EntityAttribute,
    EntityNode,
    Graph,
    GraphError,
    JoinTree,
    NodeNotFoundError,
    TreeEdge,
    derived_nodes_in,
    generate_derived_nodes,
    has_derived_node,
    is_within_derived_caps,
    require_max_derived_per_tree,
)

KEY, MEASURE = ColumnRole.KEY, ColumnRole.MEASURE


def column(name: str, role: ColumnRole = KEY) -> EntityAttribute:
    return EntityAttribute(name, name.replace("_", " "), role)


def table(name: str, *columns: EntityAttribute) -> EntityNode:
    return EntityNode(name, [column("id"), *columns], primary_key=("id",))


def link(graph: Graph, source: str, key: str, target: str) -> None:
    edge_id = f"{source}_{key}_fk"
    graph.add_foreign_key(source, key, target, "id", "of", "has", edge_id=edge_id)


def base_shop() -> Graph:
    """customer <- orders <- order_items, customer <- complaints."""
    graph = Graph(
        "shop",
        [
            table("customer"),
            table("orders", column("customer_id"), column("total_amount", MEASURE)),
            table("complaints", column("customer_id")),
            table("order_items", column("order_id")),
        ],
    )
    link(graph, "orders", "customer_id", "customer")
    link(graph, "complaints", "customer_id", "customer")
    link(graph, "order_items", "order_id", "orders")
    return graph


def extended_shop() -> Graph:
    """base_shop plus its derived nodes for max_aggs=1."""
    return generate_derived_nodes(base_shop(), 1)


TWO_SOURCES = ("complaints_by_customer", "customer", "orders_by_customer")
SAME_SOURCE = ("customer", "orders_by_customer", "orders_by_customer__total_amount")
THREE_SOURCES = (
    "complaints_by_customer",
    "customer",
    "order_items_by_order",
    "orders",
    "orders_by_customer",
)


def test_default_cap_is_two() -> None:
    assert DEFAULT_MAX_DERIVED_PER_TREE == 2


def test_the_shop_has_the_expected_derived_nodes() -> None:
    names = {node.name for node in extended_shop().nodes if node.is_derived}
    assert names == {
        "complaints_by_customer",
        "order_items_by_order",
        "orders_by_customer",
        "orders_by_customer__total_amount",
    }


@pytest.mark.parametrize("value", [0, 1, 2, 10])
def test_valid_caps_are_accepted(value: int) -> None:
    require_max_derived_per_tree(value)


@pytest.mark.parametrize("value", [-1, True, False, 1.0, "2", None])
def test_invalid_caps_raise(value: object) -> None:
    with pytest.raises(GraphError, match="max_derived_per_tree"):
        require_max_derived_per_tree(value)


def test_derived_nodes_in_lists_only_the_derived_tables() -> None:
    names = [node.name for node in derived_nodes_in(extended_shop(), TWO_SOURCES)]
    assert names == ["complaints_by_customer", "orders_by_customer"]


def test_derived_nodes_in_raises_for_an_unknown_table() -> None:
    with pytest.raises(NodeNotFoundError):
        derived_nodes_in(extended_shop(), ["customer", "nowhere"])


def test_tables_without_derived_nodes_always_keep_the_caps() -> None:
    graph = extended_shop()
    assert is_within_derived_caps(graph, ("customer", "orders"), 0)
    assert is_within_derived_caps(graph, ("customer",), 0)


def test_two_summaries_of_different_sources_keep_the_default_cap() -> None:
    assert is_within_derived_caps(extended_shop(), TWO_SOURCES, 2)


def test_two_summaries_break_a_cap_of_one() -> None:
    assert not is_within_derived_caps(extended_shop(), TWO_SOURCES, 1)


def test_two_summaries_of_the_same_source_are_left_out() -> None:
    assert not is_within_derived_caps(extended_shop(), SAME_SOURCE, 5)


def test_three_summaries_need_a_cap_of_three() -> None:
    graph = extended_shop()
    assert not is_within_derived_caps(graph, THREE_SOURCES, 2)
    assert is_within_derived_caps(graph, THREE_SOURCES, 3)


def test_a_summary_with_its_own_source_table_is_kept() -> None:
    tables = ("customer", "orders", "orders_by_customer")
    assert is_within_derived_caps(extended_shop(), tables, 1)


def test_a_derived_node_alone_is_not_a_tree() -> None:
    assert not is_within_derived_caps(extended_shop(), ("orders_by_customer",), 2)


def test_a_cap_of_zero_leaves_out_every_derived_node() -> None:
    tables = ("customer", "orders_by_customer")
    assert not is_within_derived_caps(extended_shop(), tables, 0)


def test_is_within_derived_caps_rejects_an_invalid_cap() -> None:
    with pytest.raises(GraphError, match="max_derived_per_tree"):
        is_within_derived_caps(extended_shop(), ("customer",), -1)


def test_is_within_derived_caps_raises_for_an_unknown_table() -> None:
    with pytest.raises(NodeNotFoundError):
        is_within_derived_caps(extended_shop(), ("customer", "nowhere"), 2)


def test_has_derived_node_tells_trees_apart() -> None:
    graph = extended_shop()
    plain = JoinTree("customer", ("customer",), (), graph=graph)
    assert not has_derived_node(graph, plain)
    edge_id = "orders_by_customer(customer_id)->customer(id)"
    edge = TreeEdge(edge_id, "customer", "orders_by_customer")
    summary = JoinTree(
        "customer", ("customer", "orders_by_customer"), (edge,), graph=graph
    )
    assert has_derived_node(graph, summary)
