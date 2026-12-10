"""Definition of done for ANT-80 on joins_shop: generate its derived nodes.

Never skipped: start the database with `docker compose up -d`.
"""

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import fetch_schema_graph
from brutal_sql.graph import (
    ColumnRole,
    EdgeType,
    Graph,
    GraphError,
)
from brutal_sql.graph import derived_nodes as derived_nodes_module
from brutal_sql.graph import generate_derived_nodes

pytestmark = pytest.mark.postgres

COUNT_ONLY_NAMES = [
    "orders_by_customer",
    "complaints_by_customer",
    "complaints_by_order",
    "order_items_by_order",
    "order_items_by_product",
]


def non_self_foreign_keys(graph: Graph) -> list[tuple[str, str]]:
    """(table, column) of each forward FK edge between two different tables."""
    return [
        (node.name, edge.source_field)
        for node in graph.nodes
        if not node.is_mirror
        for edge in node.edges
        if edge.edge_type is EdgeType.FORWARD
        and graph.get_node(edge.target_table).mirror_of is None
    ]


def measure_count(graph: Graph, table: str) -> int:
    attributes = graph.get_node(table).attributes
    return sum(attribute.role is ColumnRole.MEASURE for attribute in attributes)


def derived_names(graph: Graph) -> list[str]:
    return [node.name for node in graph.nodes if node.is_derived]


def test_one_node_per_foreign_key_and_single_item(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    foreign_keys = non_self_foreign_keys(graph)
    assert len(foreign_keys) == 5
    expected = sum(1 + measure_count(graph, table) for table, _ in foreign_keys)
    extended = generate_derived_nodes(graph, 1)
    assert len(derived_names(extended)) == expected


def test_count_only_nodes_and_suffixed_nodes_exist(
    joins_shop_schema: ConnectionSettings,
) -> None:
    names = derived_names(
        generate_derived_nodes(fetch_schema_graph(joins_shop_schema), 1)
    )
    for name in [*COUNT_ONLY_NAMES, "orders_by_customer__total_amount"]:
        assert name in names
    assert not any(name.startswith("employee_by") for name in names)


def test_derived_nodes_are_exactly_the_hand_counted_eight(
    joins_shop_schema: ConnectionSettings,
) -> None:
    extended = generate_derived_nodes(fetch_schema_graph(joins_shop_schema), 1)
    assert derived_names(extended) == [
        "complaints_by_customer",
        "complaints_by_order",
        "order_items_by_order",
        "order_items_by_order__quantity",
        "order_items_by_product",
        "order_items_by_product__quantity",
        "orders_by_customer",
        "orders_by_customer__total_amount",
    ]
    for name in COUNT_ONLY_NAMES:
        definition = extended.get_node(name).derived_from
        assert definition.count_column == "id" and definition.agg_columns == ()


def test_the_fetched_graph_is_unchanged(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    before = graph.to_json()
    extended = generate_derived_nodes(graph, 2)
    assert graph.to_json() == before
    assert derived_names(graph) == []
    assert len(extended.nodes) > len(graph.nodes)


def test_exceeding_the_cap_raises_before_building(
    joins_shop_schema: ConnectionSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    before = graph.to_json()
    calls: list[object] = []
    monkeypatch.setattr(
        derived_nodes_module,
        "build_derived_node",
        lambda *args, **_: calls.append(args),
    )
    with pytest.raises(GraphError, match="more than max_derived_nodes=4"):
        generate_derived_nodes(graph, 1, max_derived_nodes=4)
    assert calls == []
    assert graph.to_json() == before
