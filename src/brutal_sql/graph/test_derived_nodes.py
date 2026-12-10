"""Tests for generating the derived nodes of a graph (no database)."""

import pytest

from brutal_sql.graph import (
    DEFAULT_MAX_DERIVED_NODES,
    ColumnRole,
    DerivedSource,
    EntityAttribute,
    EntityNode,
    Graph,
    GraphError,
    MirrorSource,
    derived_node_sources,
)
from brutal_sql.graph import derived_nodes as derived_nodes_module
from brutal_sql.graph import generate_derived_nodes

KEY, MEASURE, CATEGORY = ColumnRole.KEY, ColumnRole.MEASURE, ColumnRole.CATEGORY
LINE_KEY = ("order_id", "line_no")


def table(name: str, primary_key: tuple[str, ...], *columns: tuple) -> EntityNode:
    attributes = [
        EntityAttribute(column, column.replace("_", " "), role)
        for column, role in columns
    ]
    return EntityNode(name, attributes, primary_key=primary_key)


def shop_tables() -> list[EntityNode]:
    """customer, orders (two measures), lines (two-column key), shipments, staff."""
    return [
        table("customer", ("id",), ("id", KEY), ("country", CATEGORY)),
        table(
            "orders",
            ("id",),
            ("id", KEY),
            ("customer_id", KEY),
            ("total_amount", MEASURE),
            ("discount", MEASURE),
        ),
        table("lines", LINE_KEY, ("order_id", KEY), ("line_no", KEY), ("qty", MEASURE)),
        table("shipments", ("id",), ("id", KEY), ("order_id", KEY), ("line_no", KEY)),
        table("staff", ("id",), ("id", KEY), ("boss_id", KEY)),
    ]


def add_bosses_mirror(graph: Graph) -> None:
    """Add the bosses mirror of staff and the staff.boss_id self-reference."""
    mirror = MirrorSource("staff", "boss_id", "id", (("id", "id"),))
    graph.add_node(
        EntityNode(
            "bosses",
            table("b", ("id",), ("id", KEY)).attributes,
            mirror_of=mirror,
            primary_key=("id",),
        )
    )
    graph.add_foreign_key("staff", "boss_id", "bosses", "id", "reports to", "boss of")


def shop_graph() -> Graph:
    """customer <- orders <- lines <- shipments (two columns); staff -> bosses."""
    graph = Graph("shop", shop_tables())
    graph.add_foreign_key("orders", "customer_id", "customer", "id", "by", "places")
    graph.add_foreign_key("lines", "order_id", "orders", "id", "of", "has")
    graph.add_composite_foreign_key(
        "shipments", list(LINE_KEY), "lines", list(LINE_KEY), "ships", "shipped by"
    )
    add_bosses_mirror(graph)
    return graph


def derived_names(graph: Graph) -> list[str]:
    return [node.name for node in graph.nodes if node.is_derived]


def test_max_aggs_one_gives_one_node_per_item_in_stable_order() -> None:
    extended = generate_derived_nodes(shop_graph(), 1)
    assert derived_names(extended) == [
        "lines_by_order__qty",
        "orders_by_customer",
        "orders_by_customer__discount",
        "orders_by_customer__total_amount",
    ]


def test_lines_without_a_counted_key_get_only_agg_nodes() -> None:
    sources = derived_node_sources(shop_graph(), 1)
    assert sources[0] == DerivedSource("lines", "order_id", None, ("qty",))


def test_max_aggs_two_adds_every_pair_after_the_singles() -> None:
    names = [
        s.name
        for s in derived_node_sources(shop_graph(), 2)
        if s.source_table == "orders"
    ]
    assert names == [
        "orders_by_customer",
        "orders_by_customer__discount",
        "orders_by_customer__total_amount",
        "orders_by_customer__count__discount",
        "orders_by_customer__count__total_amount",
        "orders_by_customer__discount__total_amount",
    ]


def test_max_aggs_above_the_item_count_stops_at_all_items() -> None:
    sources = derived_node_sources(shop_graph(), 5)
    assert len([s for s in sources if s.source_table == "orders"]) == 7


def test_self_reference_to_a_mirror_and_composite_keys_are_left_out() -> None:
    sources = derived_node_sources(shop_graph(), 3)
    assert {s.source_table for s in sources} == {"orders", "lines"}


def test_derived_nodes_get_the_generated_columns() -> None:
    node = generate_derived_nodes(shop_graph(), 1).get_node("orders_by_customer")
    assert [attribute.name for attribute in node.attributes] == [
        "customer_id",
        "count_orders",
    ]
    assert node.derived_from == DerivedSource("orders", "customer_id", "id")


def test_the_original_graph_is_unchanged() -> None:
    graph = shop_graph()
    before = graph.to_json()
    extended = generate_derived_nodes(graph, 2)
    assert graph.to_json() == before
    assert extended is not graph
    assert derived_names(graph) == []


def test_generating_twice_gives_the_same_graph() -> None:
    graph = shop_graph()
    assert generate_derived_nodes(graph, 2).to_json() == (
        generate_derived_nodes(graph, 2).to_json()
    )


def test_a_cap_exactly_met_does_not_raise() -> None:
    extended = generate_derived_nodes(shop_graph(), 1, max_derived_nodes=4)
    assert len(derived_names(extended)) == 4


def test_exceeding_the_cap_raises_before_any_node_is_built(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built: list[str] = []
    monkeypatch.setattr(
        derived_nodes_module,
        "build_derived_node",
        lambda *args, **_: built.append(args[1]),
    )
    graph = shop_graph()
    before = graph.to_json()
    with pytest.raises(GraphError, match="would get 4 derived nodes"):
        generate_derived_nodes(graph, 1, max_derived_nodes=3)
    assert built == []
    assert graph.to_json() == before


def test_default_cap_is_200() -> None:
    assert DEFAULT_MAX_DERIVED_NODES == 200


@pytest.mark.parametrize("bad", [0, -1, True, "1", 1.0, None])
def test_invalid_max_aggs_raises(bad: object) -> None:
    with pytest.raises(GraphError, match="max_aggs must be an integer"):
        generate_derived_nodes(shop_graph(), bad)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad", [0, -5, False, "200", 2.5])
def test_invalid_max_derived_nodes_raises(bad: object) -> None:
    with pytest.raises(GraphError, match="max_derived_nodes must be an integer"):
        generate_derived_nodes(shop_graph(), 1, max_derived_nodes=bad)  # type: ignore


def test_a_graph_that_is_not_a_graph_raises() -> None:
    with pytest.raises(GraphError, match="not a Graph"):
        derived_node_sources("shop", 1)  # type: ignore[arg-type]


def test_a_graph_without_foreign_keys_has_no_derived_nodes() -> None:
    graph = Graph("lonely", [shop_tables()[1]])
    assert derived_names(generate_derived_nodes(graph, 2)) == []


def test_derived_nodes_already_in_the_graph_are_not_sources() -> None:
    extended = generate_derived_nodes(shop_graph(), 1)
    again = derived_node_sources(extended, 1)
    assert again == derived_node_sources(shop_graph(), 1)
