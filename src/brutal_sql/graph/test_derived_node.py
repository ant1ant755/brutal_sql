"""Tests for building derived nodes and checking them against a graph (no database)."""

import pytest

from brutal_sql.graph import (
    AttributeNotFoundError,
    ColumnRole,
    DerivedSource,
    EntityAttribute,
    EntityNode,
    Graph,
    GraphError,
    MirrorSource,
    NodeNotFoundError,
    build_derived_node,
    require_derived_source,
)

KEY, MEASURE, CATEGORY, DATE = (
    ColumnRole.KEY,
    ColumnRole.MEASURE,
    ColumnRole.CATEGORY,
    ColumnRole.DATE,
)
LINE_KEY = ("order_id", "line_no")


def attributes(*columns: tuple[str, ColumnRole]) -> list[EntityAttribute]:
    return [
        EntityAttribute(name, name.replace("_", " "), role) for name, role in columns
    ]


def table(name: str, primary_key: tuple[str, ...], *columns: tuple) -> EntityNode:
    return EntityNode(name, attributes(*columns), primary_key=primary_key)


def shop_tables() -> list[EntityNode]:
    """customer, orders (with two measures), lines (two-column key), shipments."""
    return [
        table("customer", ("id",), ("id", KEY), ("country", CATEGORY)),
        table(
            "orders",
            ("id",),
            ("id", KEY),
            ("customer_id", KEY),
            ("ordered_at", DATE),
            ("total_amount", MEASURE),
            ("discount", MEASURE),
        ),
        table("lines", LINE_KEY, ("order_id", KEY), ("line_no", KEY), ("qty", MEASURE)),
        table("shipments", ("id",), ("id", KEY), ("order_id", KEY), ("line_no", KEY)),
    ]


def shop_graph() -> Graph:
    """customer <- orders (customer_id) <- lines, lines <- shipments on two columns."""
    graph = Graph("shop", shop_tables())
    graph.add_foreign_key("orders", "customer_id", "customer", "id", "by", "places")
    graph.add_foreign_key("lines", "order_id", "orders", "id", "of", "has")
    graph.add_composite_foreign_key(
        "shipments", list(LINE_KEY), "lines", list(LINE_KEY), "ships", "shipped by"
    )
    return graph


def orders_by_customer(graph: Graph, **items: object) -> EntityNode:
    return build_derived_node(graph, "orders", "customer_id", max_aggs=2, **items)


def test_orders_by_customer_with_one_count_builds() -> None:
    node = orders_by_customer(shop_graph())
    assert node.name == "orders_by_customer"
    assert [attribute.name for attribute in node.attributes] == [
        "customer_id",
        "count_orders",
    ]
    assert node.is_derived and not node.is_mirror
    assert node.derived_from == DerivedSource("orders", "customer_id", "id")
    assert node.primary_key == ("customer_id",)
    assert node.edges == []


def test_key_gets_role_key_and_aggregates_role_measure() -> None:
    node = orders_by_customer(shop_graph(), agg_columns=["total_amount"])
    roles = {attribute.name: attribute.role for attribute in node.attributes}
    assert roles == {"customer_id": KEY, "count_orders": MEASURE, "agg1": MEASURE}
    readable = [attribute.readable_name for attribute in node.attributes]
    assert readable == ["customer id", "number of orders", "aggregate of total amount"]
    assert node.name == "orders_by_customer__count__total_amount"


def test_agg_only_node_gets_measure_suffix() -> None:
    node = orders_by_customer(shop_graph(), count=False, agg_columns=["total_amount"])
    assert node.name == "orders_by_customer__total_amount"
    assert [attribute.name for attribute in node.attributes] == ["customer_id", "agg1"]


def test_derived_node_can_be_added_to_the_graph() -> None:
    graph = shop_graph()
    graph.add_node(orders_by_customer(graph))
    assert graph.get_node("orders_by_customer").is_derived
    assert not graph.get_node("orders").is_derived


def test_key_that_is_not_a_foreign_key_column_raises() -> None:
    with pytest.raises(GraphError, match="not a one-column foreign key"):
        build_derived_node(shop_graph(), "orders", "ordered_at", max_aggs=1)


def test_key_that_is_one_column_of_a_composite_foreign_key_raises() -> None:
    with pytest.raises(GraphError, match="not a one-column foreign key"):
        build_derived_node(shop_graph(), "shipments", "order_id", max_aggs=1)


def test_key_that_is_not_a_column_raises() -> None:
    with pytest.raises(AttributeNotFoundError, match="no_such"):
        build_derived_node(shop_graph(), "orders", "no_such", max_aggs=1)


def test_no_aggregate_item_raises() -> None:
    with pytest.raises(GraphError, match="at least one aggregate item"):
        orders_by_customer(shop_graph(), count=False)


def test_more_than_max_aggs_items_raises() -> None:
    with pytest.raises(GraphError, match="more than max_aggs=2"):
        orders_by_customer(shop_graph(), agg_columns=["total_amount", "discount"])


@pytest.mark.parametrize("max_aggs", [0, -1, True, 1.5, "2"])
def test_invalid_max_aggs_raises(max_aggs: object) -> None:
    with pytest.raises(GraphError, match="max_aggs"):
        build_derived_node(shop_graph(), "orders", "customer_id", max_aggs=max_aggs)


def test_source_that_is_a_derived_node_raises() -> None:
    graph = shop_graph()
    graph.add_node(orders_by_customer(graph))
    with pytest.raises(GraphError, match="one level only"):
        build_derived_node(graph, "orders_by_customer", "customer_id", max_aggs=1)


def test_source_that_is_a_mirror_raises() -> None:
    graph = shop_graph()
    mirror = MirrorSource("orders", "customer_id", "id", (("id", "id"),))
    graph.add_node(
        EntityNode(
            "mirror", attributes(("id", KEY)), mirror_of=mirror, primary_key=("id",)
        )
    )
    with pytest.raises(GraphError, match="is a mirror"):
        build_derived_node(graph, "mirror", "id", max_aggs=1)


def test_unknown_source_table_raises() -> None:
    with pytest.raises(NodeNotFoundError):
        build_derived_node(shop_graph(), "nowhere", "customer_id", max_aggs=1)


def test_agg_on_a_column_that_is_not_a_measure_raises() -> None:
    with pytest.raises(GraphError, match="needs 'measure'"):
        orders_by_customer(shop_graph(), count=False, agg_columns=["ordered_at"])


def test_count_without_a_one_column_primary_key_raises() -> None:
    with pytest.raises(GraphError, match="one-column primary key"):
        build_derived_node(shop_graph(), "lines", "order_id", max_aggs=1)


def test_graph_rejects_a_derived_node_whose_count_is_not_the_primary_key() -> None:
    definition = DerivedSource("orders", "customer_id", "customer_id")
    node = EntityNode(
        "orders_by_customer",
        attributes(("customer_id", KEY), ("count_orders", MEASURE)),
        derived_from=definition,
        primary_key=("customer_id",),
    )
    with pytest.raises(GraphError, match="not its one-column primary key"):
        shop_graph().add_node(node)


def test_graph_rejects_a_derived_node_built_on_a_derived_node() -> None:
    graph = shop_graph()
    graph.add_node(orders_by_customer(graph))
    definition = DerivedSource("orders_by_customer", "customer_id", "customer_id")
    node = EntityNode(
        definition.name,
        attributes(("customer_id", KEY), ("count_orders_by_customer", MEASURE)),
        derived_from=definition,
        primary_key=("customer_id",),
    )
    with pytest.raises(GraphError, match="one level only"):
        Graph("shop", [*graph.nodes, node])


def test_require_derived_source_ignores_ordinary_nodes() -> None:
    graph = shop_graph()
    require_derived_source(graph, graph.get_node("orders"))


def test_entity_rejects_attributes_that_do_not_match_the_definition() -> None:
    with pytest.raises(GraphError, match="do not match its definition"):
        EntityNode(
            "orders_by_customer",
            attributes(("customer_id", KEY)),
            derived_from=DerivedSource("orders", "customer_id", "id"),
        )


def test_entity_rejects_a_derived_from_that_is_not_a_definition() -> None:
    with pytest.raises(GraphError, match="must be a DerivedSource"):
        EntityNode("x", attributes(("id", KEY)), derived_from="orders")  # type: ignore


def test_entity_rejects_a_node_that_is_both_mirror_and_derived() -> None:
    mapping = (("customer_id", "id"), ("count_orders", "id"))
    mirror = MirrorSource("orders", "customer_id", "id", mapping)
    with pytest.raises(GraphError, match="both mirror and derived"):
        EntityNode(
            "orders_by_customer",
            attributes(("customer_id", KEY), ("count_orders", MEASURE)),
            mirror_of=mirror,
            derived_from=DerivedSource("orders", "customer_id", "id"),
        )


COUNT_ONLY = DerivedSource("orders", "customer_id", "id")


@pytest.mark.parametrize(
    ("key_role", "count_role"),
    [(CATEGORY, MEASURE), (None, MEASURE), (KEY, CATEGORY), (KEY, KEY)],
)
def test_entity_rejects_derived_columns_with_the_wrong_role(
    key_role: ColumnRole | None, count_role: ColumnRole
) -> None:
    columns = [
        EntityAttribute("customer_id", "customer id", key_role),
        EntityAttribute("count_orders", "number of orders", count_role),
    ]
    with pytest.raises(GraphError, match="needs role"):
        EntityNode(
            "orders_by_customer",
            columns,
            derived_from=COUNT_ONLY,
            primary_key=("customer_id",),
        )


@pytest.mark.parametrize(
    "primary_key", [(), ("count_orders",), ("customer_id", "count_orders")]
)
def test_entity_rejects_a_derived_primary_key_other_than_the_key(
    primary_key: tuple[str, ...],
) -> None:
    with pytest.raises(GraphError, match="primary key must be"):
        EntityNode(
            "orders_by_customer",
            attributes(("customer_id", KEY), ("count_orders", MEASURE)),
            derived_from=COUNT_ONLY,
            primary_key=primary_key,
        )
