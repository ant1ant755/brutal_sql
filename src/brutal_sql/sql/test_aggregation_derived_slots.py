"""Aggregation SQL over trees with derived nodes (no database).

A derived node's AGG slots are numbered after the aggregation's own slots
(ANT-117), so every marker of a template is unique; a COUNT-only derived
node is unchanged.
"""

import pytest

from brutal_sql.flow import find_all_join_variants, generate_aggregation_shapes
from brutal_sql.graph import (
    AggregationShape,
    CountItem,
    Graph,
    JoinTree,
    TableColumn,
    derived_nodes_in,
)
from brutal_sql.graph.test_derived_tree_caps import extended_shop
from brutal_sql.sql import SqlBuildError, build_aggregation_sql
from brutal_sql.sql.aggregation_builder import SLOT_PATTERN
from brutal_sql.sql.join_builder import build_from_lines
from brutal_sql.sql.slot_numbers import number_derived_slots
from brutal_sql.sql.test_derived_join_sql import customer_summary_tree

WITH_SLOT = "orders_by_customer__total_amount"


def count_customers_by_summary(graph: Graph, tree: JoinTree) -> AggregationShape:
    """Count customers grouped by the summary's key column."""
    group = TableColumn(tree.tables[1], "customer_id")
    count = CountItem("customer", "id")
    return AggregationShape(tree, (group,), (), (count,), graph=graph)


def has_slotted_summary(graph: Graph, tree: JoinTree) -> bool:
    return any(
        node.derived_from.agg_slots for node in derived_nodes_in(graph, tree.tables)
    )


def test_count_only_summary_builds_an_aggregation() -> None:
    graph = extended_shop()
    shape = count_customers_by_summary(graph, customer_summary_tree(graph))
    sql = build_aggregation_sql(graph, shape)
    assert 'COUNT(DISTINCT "orders"."id") AS "count_orders"' in sql
    assert sql.endswith('GROUP BY "orders_by_customer"."customer_id"')


def test_summary_with_an_agg_slot_builds_with_its_own_slot_name() -> None:
    graph = extended_shop()
    tree = customer_summary_tree(graph, child=WITH_SLOT)
    shape = count_customers_by_summary(graph, tree)
    sql = build_aggregation_sql(graph, shape)
    assert '{agg1}("orders"."total_amount") AS "agg1"' in sql
    assert SLOT_PATTERN.findall(sql) == ["agg1"]


def test_every_shape_builds_with_distinct_slot_names() -> None:
    graph = extended_shop()
    slotted = 0
    for tree in find_all_join_variants(graph, 3):
        for named in generate_aggregation_shapes(graph, tree, 1, 1):
            markers = SLOT_PATTERN.findall(build_aggregation_sql(graph, named.shape))
            assert len(set(markers)) == len(markers), tree
            own = [slot.slot_id for slot in named.shape.agg_slots]
            assert markers[: len(own)] == own
            slotted += has_slotted_summary(graph, tree)
    assert slotted > 0


def test_a_name_holding_slot_text_is_still_refused() -> None:
    graph = extended_shop()
    tree = customer_summary_tree(graph, child=WITH_SLOT)
    lines = build_from_lines(graph, tree)
    with pytest.raises(SqlBuildError, match="slot text"):
        number_derived_slots(graph, tree, [*lines, 'AS "{agg9}"'])
