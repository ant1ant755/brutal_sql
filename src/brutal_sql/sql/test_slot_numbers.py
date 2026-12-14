"""Unit tests for naming derived AGG slots apart across a tree (ANT-117)."""

import pytest

from brutal_sql.graph import (
    AggregationShape,
    AggSlot,
    ColumnRole,
    Graph,
    JoinTree,
    JoinType,
    TreeEdge,
    generate_derived_nodes,
)
from brutal_sql.graph.test_derived_tree_caps import column, link, table
from brutal_sql.sql import (
    SqlBuildError,
    build_aggregation_sql,
    build_join_sql,
    fill_agg_slots,
)
from brutal_sql.sql.aggregation_builder import SLOT_PATTERN
from brutal_sql.sql.join_builder import build_from_lines
from brutal_sql.sql.slot_numbers import derived_slot_count, number_derived_slots
from brutal_sql.sql.test_derived_join_sql import edge_between

ORDERS = "orders_by_customer__total_amount"
COMPLAINTS = "complaints_by_customer__refund"
ORDERS_SLOT = '("orders"."total_amount") AS "agg1"'
COMPLAINTS_SLOT = '("complaints"."refund") AS "agg1"'


def two_measure_shop() -> Graph:
    """customer <- orders(total_amount), customer <- complaints(refund)."""
    graph = Graph(
        "shop",
        [
            table("customer"),
            table(
                "orders",
                column("customer_id"),
                column("total_amount", ColumnRole.MEASURE),
            ),
            table(
                "complaints",
                column("customer_id"),
                column("refund", ColumnRole.MEASURE),
            ),
        ],
    )
    link(graph, "orders", "customer_id", "customer")
    link(graph, "complaints", "customer_id", "customer")
    return generate_derived_nodes(graph, 1)


GRAPH = two_measure_shop()


def two_summaries(join_type: JoinType = JoinType.INNER) -> JoinTree:
    """customer joined to both slotted summaries (ANTI/SEMI wrapped)."""
    filters = (JoinType.ANTI, JoinType.SEMI)
    edges = tuple(
        TreeEdge(
            edge_between(GRAPH, "customer", child),
            "customer",
            child,
            kind,
            kind in filters,
        )
        for child, kind in ((ORDERS, JoinType.INNER), (COMPLAINTS, join_type))
    )
    return JoinTree("customer", ("customer", ORDERS, COMPLAINTS), edges, graph=GRAPH)


def test_two_summaries_in_one_tree_get_distinct_slot_names() -> None:
    sql = build_join_sql(GRAPH, two_summaries())
    assert SLOT_PATTERN.findall(sql) == ["agg1", "agg2"]
    assert "{agg1}" + ORDERS_SLOT in sql and "{agg2}" + COMPLAINTS_SLOT in sql


def test_a_summary_inside_a_semi_branch_is_numbered_too() -> None:
    sql = build_join_sql(GRAPH, two_summaries(JoinType.SEMI))
    assert SLOT_PATTERN.findall(sql) == ["agg1", "agg2"]


def test_each_slot_is_filled_with_its_own_function() -> None:
    sql = fill_agg_slots(
        build_join_sql(GRAPH, two_summaries()), {"agg1": "SUM", "agg2": "MAX"}
    )
    assert "SUM" + ORDERS_SLOT in sql and "MAX" + COMPLAINTS_SLOT in sql


def test_outer_columns_still_read_the_subquery_alias() -> None:
    sql = build_join_sql(GRAPH, two_summaries())
    assert f'"{ORDERS}"."agg1"' in sql and f'"{COMPLAINTS}"."agg1"' in sql


def test_an_aggregation_numbers_the_summaries_after_its_own_slots() -> None:
    tree = two_summaries()
    slot = AggSlot("agg1", ORDERS, "agg1")
    shape = AggregationShape(tree, (), (slot,), (), graph=GRAPH)
    sql = build_aggregation_sql(GRAPH, shape)
    assert SLOT_PATTERN.findall(sql) == ["agg1", "agg2", "agg3"]
    assert sql.startswith(f'SELECT {{agg1}}("{ORDERS}"."agg1") AS "agg1"')
    assert "{agg2}" + ORDERS_SLOT in sql and "{agg3}" + COMPLAINTS_SLOT in sql


def test_first_slot_moves_every_number() -> None:
    lines = build_from_lines(GRAPH, two_summaries(), first_slot=5)
    assert SLOT_PATTERN.findall("\n".join(lines)) == ["agg5", "agg6"]


def test_derived_slot_count_counts_every_summary_slot() -> None:
    assert derived_slot_count(GRAPH, two_summaries()) == 2


def test_a_tree_without_slots_is_unchanged() -> None:
    lines = ["FROM x", 'JOIN (SELECT COUNT(*) AS "n") AS "y"']
    tree = JoinTree("customer", ("customer",), (), graph=GRAPH)
    assert number_derived_slots(GRAPH, tree, lines) == lines


@pytest.mark.parametrize("first_slot", [0, -1, 1.0, True, "1", None])
def test_bad_first_slot_raises(first_slot: object) -> None:
    with pytest.raises(SqlBuildError, match="first_slot"):
        number_derived_slots(GRAPH, two_summaries(), [], first_slot)  # type: ignore


@pytest.mark.parametrize("extra", ['AS "{agg7}"', ""])
def test_markers_that_do_not_match_the_summaries_raise(extra: str) -> None:
    lines = build_from_lines(GRAPH, two_summaries())
    changed = (
        [*lines, extra] if extra else [line.replace("{agg2}", "") for line in lines]
    )
    with pytest.raises(SqlBuildError, match="slot text"):
        number_derived_slots(GRAPH, two_summaries(), changed)


def test_a_marker_in_a_column_name_raises() -> None:
    tree = JoinTree("customer", ("customer",), (), graph=GRAPH)
    with pytest.raises(SqlBuildError, match="slot text"):
        number_derived_slots(GRAPH, tree, ['SELECT "{agg1}"'])


def test_a_count_only_summary_has_no_slot_to_number() -> None:
    tree = JoinTree(
        "customer",
        ("customer", "orders_by_customer"),
        (
            TreeEdge(
                edge_between(GRAPH, "customer", "orders_by_customer"),
                "customer",
                "orders_by_customer",
                JoinType.INNER,
            ),
        ),
        graph=GRAPH,
    )
    assert derived_slot_count(GRAPH, tree) == 0
