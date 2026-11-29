"""Tests for AGG slot sets (no database)."""

import pytest

from brutal_sql.graph import (
    AggregationShape,
    AggSlot,
    ColumnRole,
    EntityAttribute,
    EntityNode,
    Graph,
    GraphError,
    JoinTree,
    JoinTreeError,
    JoinType,
    TableColumn,
    TreeEdge,
    agg_slot_sets,
    find_spanning_trees,
    measure_columns,
)
from brutal_sql.graph.test_aggregation_shape import make_roled_graph
from brutal_sql.graph.test_join_tree import ORDERS_CUSTOMER


def measures_graph(measures: int) -> Graph:
    """One table with many measures, plus a key, a category and a date."""
    attributes = [
        EntityAttribute(f"m{i:02d}", f"m{i:02d}", ColumnRole.MEASURE)
        for i in range(measures)
    ]
    attributes += [
        EntityAttribute(name, name, role)
        for name, role in [
            ("id", ColumnRole.KEY),
            ("kind", ColumnRole.CATEGORY),
            ("day", ColumnRole.DATE),
            ("note", ColumnRole.TEXT),
        ]
    ]
    return Graph("s", [EntityNode("facts", attributes)])


def single(graph: Graph) -> JoinTree:
    """The one-table tree over facts."""
    return JoinTree("facts", ("facts",), (), graph=graph)


def test_ten_measures_and_max_two_give_56_sets() -> None:
    graph = measures_graph(10)
    sets = agg_slot_sets(graph, single(graph), 2)
    assert len(sets) == 1 + 10 + 45 == 56
    assert sets[0] == ()


def test_only_measure_columns_get_slots() -> None:
    graph = measures_graph(3)
    columns = {
        (slot.table, slot.column)
        for slots in agg_slot_sets(graph, single(graph), 3)
        for slot in slots
    }
    assert columns == {("facts", "m00"), ("facts", "m01"), ("facts", "m02")}


def test_slot_ids_are_numbered_in_column_order_and_stable() -> None:
    graph = measures_graph(3)
    first = agg_slot_sets(graph, single(graph), 2)
    assert first == agg_slot_sets(measures_graph(3), single(graph), 2)
    assert first[4] == (
        AggSlot("agg1", "facts", "m00"),
        AggSlot("agg2", "facts", "m01"),
    )
    assert [s[0].slot_id for s in first[1:4]] == ["agg1", "agg1", "agg1"]


def test_slot_sets_build_valid_shapes() -> None:
    graph = make_roled_graph()
    tree = find_spanning_trees(graph, ["customers", "orders"])[0]
    for slots in agg_slot_sets(graph, tree, 2)[1:]:
        assert AggregationShape(tree, (), slots, (), graph=graph)


@pytest.mark.parametrize("join_type", [JoinType.ANTI, JoinType.SEMI])
def test_measures_inside_an_anti_or_semi_branch_are_left_out(
    join_type: JoinType,
) -> None:
    graph = make_roled_graph()
    edge = TreeEdge(ORDERS_CUSTOMER, "customers", "orders", join_type, wrapped=True)
    tree = JoinTree("customers", ("customers", "orders"), (edge,), graph=graph)
    assert measure_columns(graph, tree) == [TableColumn("customers", "age")]


def test_max_aggs_zero_gives_only_the_empty_set() -> None:
    graph = measures_graph(4)
    assert agg_slot_sets(graph, single(graph), 0) == [()]


@pytest.mark.parametrize("cap", [-1, 2.0, "2", None, False])
def test_a_bad_max_aggs_is_rejected(cap: object) -> None:
    graph = measures_graph(2)
    with pytest.raises(GraphError, match="max_aggs must be an integer"):
        agg_slot_sets(graph, single(graph), cap)  # type: ignore[arg-type]


def test_a_non_tree_is_rejected() -> None:
    graph = measures_graph(2)
    with pytest.raises(JoinTreeError, match="not a JoinTree"):
        agg_slot_sets(graph, "facts", 1)  # type: ignore[arg-type]


def test_measure_columns_rejects_a_non_tree() -> None:
    with pytest.raises(JoinTreeError, match="not a JoinTree"):
        measure_columns(measures_graph(2), "facts")  # type: ignore[arg-type]
