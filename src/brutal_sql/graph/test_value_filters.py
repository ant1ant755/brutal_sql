"""Unit tests for value-slot variants of join trees (no database)."""

import pytest

from brutal_sql.graph import (
    Graph,
    JoinTree,
    JoinTreeError,
    JoinType,
    TableColumn,
    TreeEdge,
    ValueSlot,
    ValueSlotError,
    ValueSlotVariant,
    ValueType,
    generate_derived_nodes,
    generate_value_slot_variants,
    semi_edges_to_derived_nodes,
    value_slot_columns,
    value_slot_variants,
)
from brutal_sql.graph.test_derived_tree_caps import base_shop, extended_shop
from brutal_sql.sql.test_derived_join_sql import customer_summary_tree, edge_between

COUNT_COLUMN = TableColumn("orders_by_customer", "count_orders")
BOTH_NODE = "orders_by_customer__count__total_amount"


def two_summaries_tree(graph: Graph, first: JoinType, second: JoinType) -> JoinTree:
    """customer -> orders_by_customer (first), customer -> complaints_by_customer."""
    edges = [
        TreeEdge(
            edge_between(graph, "customer", child),
            "customer",
            child,
            join_type,
            join_type in (JoinType.ANTI, JoinType.SEMI),
        )
        for child, join_type in (
            ("orders_by_customer", first),
            ("complaints_by_customer", second),
        )
    ]
    tables = ("customer", "orders_by_customer", "complaints_by_customer")
    return JoinTree("customer", tables, tuple(edges), graph=graph)


def test_a_semi_edge_to_a_count_summary_gives_one_variant_on_its_count() -> None:
    graph = extended_shop()
    tree = customer_summary_tree(graph, JoinType.SEMI)
    variants = value_slot_variants(graph, tree)
    slot = ValueSlot("value1", COUNT_COLUMN, ValueType.NUMBER)
    assert variants == [ValueSlotVariant(tree, (slot,))]


def test_a_count_and_agg_summary_gives_one_variant_per_column() -> None:
    graph = generate_derived_nodes(base_shop(), 2)
    tree = customer_summary_tree(graph, JoinType.SEMI, BOTH_NODE)
    variants = value_slot_variants(graph, tree)
    columns = [variant.value_slots[0].column for variant in variants]
    assert columns == [
        TableColumn(BOTH_NODE, "count_orders"),
        TableColumn(BOTH_NODE, "agg1"),
    ]
    assert all(variant.value_slots[0].slot_id == "value1" for variant in variants)


def test_two_semi_summaries_give_one_variant_per_edge_and_column() -> None:
    graph = extended_shop()
    tree = two_summaries_tree(graph, JoinType.SEMI, JoinType.SEMI)
    variants = value_slot_variants(graph, tree)
    assert [len(variant.value_slots) for variant in variants] == [1, 1]
    assert {variant.value_slots[0].column.table for variant in variants} == {
        "orders_by_customer",
        "complaints_by_customer",
    }


@pytest.mark.parametrize("join_type", [JoinType.INNER, JoinType.LEFT, JoinType.ANTI])
def test_no_variant_for_a_summary_that_is_not_behind_a_semi_edge(
    join_type: JoinType,
) -> None:
    graph = extended_shop()
    tree = customer_summary_tree(graph, join_type)
    assert value_slot_variants(graph, tree) == []
    assert value_slot_columns(graph, tree) == []


def test_no_variant_for_a_semi_edge_to_a_plain_table() -> None:
    graph = extended_shop()
    tree = customer_summary_tree(graph, JoinType.SEMI, "orders")
    assert semi_edges_to_derived_nodes(graph, tree) == []
    assert value_slot_variants(graph, tree) == []


def test_generate_value_slot_variants_keeps_tree_order() -> None:
    graph = extended_shop()
    trees = [
        customer_summary_tree(graph, JoinType.INNER),
        customer_summary_tree(graph, JoinType.SEMI),
        two_summaries_tree(graph, JoinType.SEMI, JoinType.INNER),
    ]
    variants = generate_value_slot_variants(graph, trees)
    assert [variant.tree for variant in variants] == trees[1:]


def test_value_slot_variants_of_something_that_is_not_a_tree_raise() -> None:
    with pytest.raises(JoinTreeError, match="not a JoinTree"):
        value_slot_variants(extended_shop(), "customer")


@pytest.mark.parametrize(
    "slots, message",
    [
        ((), "at least one slot"),
        (("value1",), "not a ValueSlot"),
        (
            (ValueSlot("value1", COUNT_COLUMN), ValueSlot("value1", COUNT_COLUMN)),
            "repeat",
        ),
    ],
)
def test_a_bad_variant_is_rejected(slots: tuple, message: str) -> None:
    graph = extended_shop()
    tree = customer_summary_tree(graph, JoinType.SEMI)
    with pytest.raises(ValueSlotError, match=message):
        ValueSlotVariant(tree, slots)


def test_a_variant_needs_a_join_tree() -> None:
    with pytest.raises(ValueSlotError, match="not a JoinTree"):
        ValueSlotVariant("customer", (ValueSlot("value1", COUNT_COLUMN),))


def test_generate_value_slot_variants_rejects_something_that_is_not_a_tree() -> None:
    graph = extended_shop()
    with pytest.raises(JoinTreeError, match="not a JoinTree"):
        generate_value_slot_variants(graph, [customer_summary_tree(graph), "customer"])


def test_semi_edges_and_columns_of_something_that_is_not_a_tree_raise() -> None:
    with pytest.raises(JoinTreeError, match="not a JoinTree"):
        semi_edges_to_derived_nodes(extended_shop(), None)
    with pytest.raises(JoinTreeError, match="not a JoinTree"):
        value_slot_columns(extended_shop(), None)


def test_semi_edges_to_derived_nodes_finds_the_summary_edge() -> None:
    graph = extended_shop()
    tree = two_summaries_tree(graph, JoinType.SEMI, JoinType.LEFT)
    edges = semi_edges_to_derived_nodes(graph, tree)
    assert [edge.child_table for edge in edges] == ["orders_by_customer"]
    assert value_slot_columns(graph, tree) == [COUNT_COLUMN]
