"""Aggregation SQL over trees with derived nodes (no database).

A derived node with AGG slots is rejected with a clear error until its slot
names are made unique (ANT-88); a COUNT-only derived node is fine.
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


def test_summary_with_an_agg_slot_is_rejected_with_a_clear_error() -> None:
    graph = extended_shop()
    tree = customer_summary_tree(graph, child=WITH_SLOT)
    shape = count_customers_by_summary(graph, tree)
    with pytest.raises(SqlBuildError) as raised:
        build_aggregation_sql(graph, shape)
    message = str(raised.value)
    assert f"derived node {WITH_SLOT!r} has AGG slots" in message
    assert "not supported yet" in message
    assert "table or column name" not in message


def test_every_shape_builds_or_names_its_slotted_summary() -> None:
    graph = extended_shop()
    built = rejected = 0
    for tree in find_all_join_variants(graph, 3):
        for named in generate_aggregation_shapes(graph, tree, 1, 1):
            if not has_slotted_summary(graph, tree):
                build_aggregation_sql(graph, named.shape)
                built += 1
                continue
            with pytest.raises(SqlBuildError, match="has AGG slots"):
                build_aggregation_sql(graph, named.shape)
            rejected += 1
    assert built > 0 and rejected > 0
