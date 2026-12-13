"""Unit tests for pattern 6 caps and fan-out over derived nodes (ANT-86).

An aggregation shape over a tree with a derived node is a candidate only: no
new derived node is ever built from it (one level only). The derived node's
own edge repeats no rows, but an ordinary one-to-many edge next to it still
repeats the derived node's rows, so its count must not get an AGG slot there.
"""

import re

import pytest

from brutal_sql.flow.aggregation_shapes import generate_aggregation_shapes
from brutal_sql.graph import (
    DerivedSource,
    GraphError,
    JoinTree,
    JoinType,
    TableColumn,
    TreeEdge,
    build_derived_node,
    derived_node_sources,
    fan_out_safe_item_sets,
    generate_derived_nodes,
    repeated_tables,
)
from brutal_sql.sql import build_aggregation_sql
from brutal_sql.sql.test_aggregate_of_aggregate import (
    COUNT,
    GRAPH,
    country_shape,
    country_shop,
)
from brutal_sql.sql.test_derived_join_sql import customer_summary_tree, edge_between


def orders_and_summary_tree() -> JoinTree:
    """customer JOIN orders, customer JOIN orders_by_customer (all INNER)."""
    edges = tuple(
        TreeEdge(edge_between(GRAPH, "customer", child), "customer", child)
        for child in ("orders", "orders_by_customer")
    )
    tables = ("customer", "orders", "orders_by_customer")
    return JoinTree("customer", tables, edges, graph=GRAPH)


def test_sources_of_the_extended_graph_are_all_original_tables() -> None:
    sources = derived_node_sources(GRAPH, 2)
    assert sources
    assert all(not GRAPH.get_node(s.source_table).is_derived for s in sources)


def test_extended_graph_gives_no_new_definitions() -> None:
    base = derived_node_sources(GRAPH, 1)
    names = {node.name for node in GRAPH.nodes if node.is_derived}
    assert {definition.name for definition in base} == names


def test_a_derived_node_cannot_be_the_source_of_another() -> None:
    with pytest.raises(GraphError):
        build_derived_node(GRAPH, "orders_by_customer", "customer_id", max_aggs=1)


def test_generating_again_on_the_extended_graph_raises() -> None:
    with pytest.raises(GraphError):
        generate_derived_nodes(GRAPH, 1)


def test_pattern_6_sql_has_exactly_two_select_levels() -> None:
    shape = country_shape(customer_summary_tree(GRAPH))
    sql = build_aggregation_sql(GRAPH, shape)
    assert len(re.findall(r"\bSELECT\b", sql)) == 2
    assert not isinstance(shape, DerivedSource)


def test_derived_edge_repeats_nothing_so_its_count_gets_a_slot() -> None:
    tree = customer_summary_tree(GRAPH)
    assert repeated_tables(GRAPH, tree) == []
    slotted = {
        TableColumn(slot.table, slot.column)
        for slots, _ in fan_out_safe_item_sets(GRAPH, tree, 2)
        for slot in slots
    }
    assert COUNT in slotted


def test_an_orders_join_repeats_the_summary_so_its_count_gets_no_slot() -> None:
    tree = orders_and_summary_tree()
    assert "orders_by_customer" in repeated_tables(GRAPH, tree)
    shapes = generate_aggregation_shapes(GRAPH, tree, 1, 2)
    slotted = {slot.table for named in shapes for slot in named.shape.agg_slots}
    counted = {item.table for named in shapes for item in named.shape.count_items}
    assert "orders_by_customer" not in slotted
    assert "orders_by_customer" in counted


def test_a_fresh_graph_still_builds_its_derived_nodes() -> None:
    assert country_shop().get_node("orders_by_customer").is_derived


def test_left_variant_keeps_the_count_slot() -> None:
    tree = customer_summary_tree(GRAPH, JoinType.LEFT)
    shapes = generate_aggregation_shapes(GRAPH, tree, 1, 1)
    assert any(named.shape == country_shape(tree) for named in shapes)
