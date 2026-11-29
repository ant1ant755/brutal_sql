"""Tests for the aggregation shape model (no database)."""

from collections.abc import Sequence

import pytest

from brutal_sql.graph import (
    AggregationShape,
    AggregationShapeError,
    AggSlot,
    ColumnRole,
    CountItem,
    Graph,
    JoinTree,
    JoinType,
    TableColumn,
    TreeEdge,
    find_spanning_trees,
)
from brutal_sql.graph.annotation_roles import with_roles
from brutal_sql.graph.test_join_tree import ORDERS_CUSTOMER, make_graph

K, M, C, D, T = (
    ColumnRole.KEY,
    ColumnRole.MEASURE,
    ColumnRole.CATEGORY,
    ColumnRole.DATE,
    ColumnRole.TEXT,
)
ROLES = {
    "customers": {"id": K, "name": C, "address": T, "age": M, "last_order_id": K},
    "orders": {"id": K, "billing_amount": M, "customer_id": K, "order_status": C},
    "order_items": {"id": K, "order_id": K, "product_id": K, "quantity": M},
    "products": {"id": K, "name": C, "price": M},
}


def make_roled_graph() -> Graph:
    """The shop test graph with a role on every column."""
    graph = make_graph()
    nodes = [with_roles(node, ROLES[node.name]) for node in graph.nodes]
    return Graph(graph.schema_name, nodes)


@pytest.fixture
def graph() -> Graph:
    return make_roled_graph()


@pytest.fixture
def customer_orders(graph: Graph) -> JoinTree:
    return find_spanning_trees(graph, ["customers", "orders"])[0]


def anti_orders(graph: Graph) -> JoinTree:
    edge = TreeEdge(ORDERS_CUSTOMER, "customers", "orders", JoinType.ANTI, wrapped=True)
    return JoinTree("customers", ("customers", "orders"), (edge,), graph=graph)


def shape(
    graph: Graph,
    tree: object,
    groups: Sequence[object] = (),
    slots: Sequence[object] = (),
    counts: Sequence[object] = (),
) -> AggregationShape:
    """Build a shape from lists (the model checks every part)."""
    return AggregationShape(  # type: ignore[arg-type]
        tree, tuple(groups), tuple(slots), tuple(counts), graph=graph
    )


def test_group_by_a_category_with_one_measure_slot(
    graph: Graph, customer_orders: JoinTree
) -> None:
    built = shape(
        graph,
        customer_orders,
        groups=[("customers", "name")],
        slots=[AggSlot("agg1", "orders", "billing_amount")],
    )
    assert built.group_columns == (TableColumn("customers", "name"),)
    assert built.agg_slots[0].placeholder == "{agg1}"
    assert built.count_items == ()


def test_counts_and_key_and_date_groups(
    graph: Graph, customer_orders: JoinTree
) -> None:
    built = shape(
        graph,
        customer_orders,
        groups=[("customers", "id")],
        counts=[CountItem("orders"), CountItem("orders", "id")],
    )
    assert [item.counts_rows for item in built.count_items] == [True, False]


def test_a_shape_with_only_a_count_is_valid(
    graph: Graph, customer_orders: JoinTree
) -> None:
    assert shape(graph, customer_orders, counts=[CountItem("customers")])


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        (
            {"groups": [("customers", "address")]},
            "group column customers.address has role 'text'",
        ),
        (
            {"groups": [("orders", "billing_amount")]},
            "has role 'measure'; it needs category, date, key",
        ),
        (
            {"slots": [AggSlot("agg1", "orders", "order_status")]},
            "agg slot orders.order_status has role 'category'; it needs measure",
        ),
        (
            {"slots": [AggSlot("agg1", "orders", "id")]},
            "agg slot orders.id has role 'key'",
        ),
        (
            {"counts": [CountItem("orders", "billing_amount")]},
            "distinct count orders.billing_amount has role 'measure'",
        ),
        (
            {"groups": [("customers", "nope")]},
            "customers.nope is not a column of customers",
        ),
        ({"groups": [("products", "name")]}, "products.name is not in an output table"),
        ({}, "needs at least one group column, agg slot or count item"),
    ],
)
def test_invalid_shapes_are_rejected(
    graph: Graph, customer_orders: JoinTree, kwargs: dict, message: str
) -> None:
    with pytest.raises(AggregationShapeError, match=message.replace("(", r"\(")):
        shape(graph, customer_orders, **kwargs)


def test_a_column_inside_an_anti_branch_is_rejected(graph: Graph) -> None:
    with pytest.raises(
        AggregationShapeError, match="orders.billing_amount is not in an output table"
    ):
        shape(
            graph,
            anti_orders(graph),
            slots=[AggSlot("agg1", "orders", "billing_amount")],
        )


def test_counting_rows_of_an_anti_table_is_rejected(graph: Graph) -> None:
    with pytest.raises(AggregationShapeError, match="count of orders rows"):
        shape(graph, anti_orders(graph), counts=[CountItem("orders")])


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        (
            {"groups": [("customers", "name"), ("customers", "name")]},
            "column customers.name appears twice",
        ),
        (
            {"groups": [("customers", "id")], "counts": [CountItem("customers", "id")]},
            "column customers.id appears twice",
        ),
        (
            {
                "slots": [
                    AggSlot("agg1", "orders", "billing_amount"),
                    AggSlot("agg1", "customers", "age"),
                ]
            },
            "slot id agg1 appears twice",
        ),
        (
            {"counts": [CountItem("orders"), CountItem("orders")]},
            "count item .* appears twice",
        ),
    ],
)
def test_repeats_are_rejected(
    graph: Graph, customer_orders: JoinTree, kwargs: dict, message: str
) -> None:
    with pytest.raises(AggregationShapeError, match=message):
        shape(graph, customer_orders, **kwargs)


def test_a_column_without_a_role_is_rejected(customer_orders: JoinTree) -> None:
    with pytest.raises(AggregationShapeError, match="has role None"):
        shape(make_graph(), customer_orders, groups=[("customers", "name")])


@pytest.mark.parametrize("slot_id", ["agg0", "agg", "AGG1", "x1", "agg01", 1])
def test_a_bad_slot_id_is_rejected(slot_id: object) -> None:
    with pytest.raises(AggregationShapeError, match="slot id must look like agg1"):
        AggSlot(slot_id, "orders", "billing_amount")  # type: ignore[arg-type]


def test_parts_must_have_the_right_types(
    graph: Graph, customer_orders: JoinTree
) -> None:
    with pytest.raises(AggregationShapeError, match="not a JoinTree"):
        shape(graph, "customers", counts=[CountItem("customers")])
    with pytest.raises(AggregationShapeError, match="agg_slots must all be AggSlot"):
        shape(graph, customer_orders, slots=[("agg1", "orders", "billing_amount")])
    with pytest.raises(
        AggregationShapeError, match="count_items must all be CountItem"
    ):
        shape(graph, customer_orders, counts=["orders"])
