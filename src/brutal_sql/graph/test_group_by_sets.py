"""Tests for GROUP BY sets (no database)."""

import pytest

from brutal_sql.graph import (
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
    eligible_group_columns,
    find_spanning_trees,
    group_by_sets,
)
from brutal_sql.graph.join_variants import reroot_tree
from brutal_sql.graph.test_aggregation_shape import make_roled_graph
from brutal_sql.graph.test_join_tree import ORDERS_CUSTOMER


def wide_table_graph(category_columns: int) -> Graph:
    """One table with many category columns, a text and a measure column."""
    attributes = [
        EntityAttribute(f"c{i:02d}", f"c{i:02d}", ColumnRole.CATEGORY)
        for i in range(category_columns)
    ]
    attributes += [
        EntityAttribute("note", "note", ColumnRole.TEXT),
        EntityAttribute("amount", "amount", ColumnRole.MEASURE),
    ]
    return Graph("s", [EntityNode("wide", attributes)])


def single(graph: Graph, table: str) -> JoinTree:
    return JoinTree(table, (table,), (), graph=graph)


def test_twelve_columns_and_max_two_give_79_sets() -> None:
    graph = wide_table_graph(12)
    sets = group_by_sets(graph, single(graph, "wide"), 2)
    assert len(sets) == 1 + 12 + 66 == 79
    assert sets[0] == ()


def test_sets_come_by_size_then_name() -> None:
    graph = wide_table_graph(3)
    sets = group_by_sets(graph, single(graph, "wide"), 3)
    names = [tuple(c.column for c in group) for group in sets]
    assert names == [
        (),
        ("c00",),
        ("c01",),
        ("c02",),
        ("c00", "c01"),
        ("c00", "c02"),
        ("c01", "c02"),
        ("c00", "c01", "c02"),
    ]


def test_max_groupby_zero_gives_only_the_empty_set() -> None:
    graph = wide_table_graph(4)
    assert group_by_sets(graph, single(graph, "wide"), 0) == [()]


def test_a_cap_above_the_column_count_stops_at_all_columns() -> None:
    graph = wide_table_graph(2)
    assert len(group_by_sets(graph, single(graph, "wide"), 5)) == 4


def test_no_text_or_measure_column_is_eligible() -> None:
    graph = wide_table_graph(2)
    eligible = eligible_group_columns(graph, single(graph, "wide"))
    assert TableColumn("wide", "note") not in eligible
    assert TableColumn("wide", "amount") not in eligible


def test_the_foreign_key_column_gives_way_to_the_referenced_key() -> None:
    graph = make_roled_graph()
    tree = find_spanning_trees(graph, ["customers", "orders"])[0]
    eligible = eligible_group_columns(graph, tree)
    assert TableColumn("customers", "id") in eligible
    assert TableColumn("orders", "customer_id") not in eligible
    assert TableColumn("orders", "id") in eligible


def test_without_the_join_the_foreign_key_stays() -> None:
    graph = make_roled_graph()
    eligible = eligible_group_columns(graph, single(graph, "orders"))
    assert TableColumn("orders", "customer_id") in eligible


def test_columns_inside_an_anti_branch_are_not_eligible() -> None:
    graph = make_roled_graph()
    edge = TreeEdge(ORDERS_CUSTOMER, "customers", "orders", JoinType.ANTI, wrapped=True)
    tree = JoinTree("customers", ("customers", "orders"), (edge,), graph=graph)
    eligible = eligible_group_columns(graph, tree)
    assert all(column.table == "customers" for column in eligible)


@pytest.mark.parametrize("cap", [-1, 1.5, "2", None, True])
def test_a_bad_max_groupby_is_rejected(cap: object) -> None:
    graph = wide_table_graph(2)
    with pytest.raises(GraphError, match="max_groupby must be an integer"):
        group_by_sets(graph, single(graph, "wide"), cap)  # type: ignore[arg-type]


def two_tables_sharing_a_constraint_name() -> Graph:
    """invoice and orders both name their customer key fk_customer."""

    def node(name: str, columns: dict[str, ColumnRole]) -> EntityNode:
        return EntityNode(
            name, [EntityAttribute(c, c, role) for c, role in columns.items()]
        )

    key = ColumnRole.KEY
    graph = Graph(
        "s",
        [
            node("customer", {"id": key}),
            node("invoice", {"id": key, "customer_id": key}),
            node("orders", {"id": key, "customer_id": key}),
        ],
    )
    for table in ("invoice", "orders"):
        graph.add_foreign_key(
            table, "customer_id", "customer", "id", "a", "b", edge_id="fk_customer"
        )
    return graph


@pytest.mark.parametrize("root", ["customer", "orders"])
def test_a_shared_constraint_name_drops_the_right_table_key(root: str) -> None:
    graph = two_tables_sharing_a_constraint_name()
    tree = reroot_tree(
        graph, find_spanning_trees(graph, ["customer", "orders"])[0], root
    )
    assert eligible_group_columns(graph, tree) == [
        TableColumn("customer", "id"),
        TableColumn("orders", "id"),
    ]


def test_every_column_of_a_composite_key_is_dropped() -> None:
    key = ColumnRole.KEY
    parent = EntityNode(
        "region", [EntityAttribute(c, c, key) for c in ("country", "code")]
    )
    child = EntityNode(
        "store",
        [EntityAttribute(c, c, key) for c in ("id", "country", "code")],
    )
    graph = Graph("s", [parent, child])
    graph.add_composite_foreign_key(
        "store",
        ["country", "code"],
        "region",
        ["country", "code"],
        "a",
        "b",
        edge_id="store_region",
    )
    tree = find_spanning_trees(graph, ["region", "store"])[0]
    assert eligible_group_columns(graph, tree) == [
        TableColumn("region", "code"),
        TableColumn("region", "country"),
        TableColumn("store", "id"),
    ]


@pytest.mark.parametrize("function", [eligible_group_columns, group_by_sets])
def test_a_non_tree_is_rejected(function: object) -> None:
    graph = make_roled_graph()
    arguments = (
        (graph, "orders")
        if function is eligible_group_columns
        else (graph, "orders", 1)
    )
    with pytest.raises(JoinTreeError, match="not a JoinTree"):
        function(*arguments)  # type: ignore[operator]
