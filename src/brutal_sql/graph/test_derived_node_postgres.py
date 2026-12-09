"""Definition of done for ANT-79 on joins_shop: derived nodes live only in the graph.

Never skipped: start the database with `docker compose up -d`.
"""

import pytest
from sqlalchemy import create_engine, text

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import fetch_schema_graph
from brutal_sql.graph import Graph, build_derived_node

pytestmark = pytest.mark.postgres

LIST_RELATIONS = text(
    "SELECT table_name, table_type FROM information_schema.tables "
    "WHERE table_schema = :schema ORDER BY table_name"
)
FIND_RELATION = text("SELECT count(*) FROM pg_class WHERE relname = :name")


def list_relations(settings: ConnectionSettings) -> list[tuple[str, str]]:
    engine = create_engine(settings.to_sqlalchemy_url())
    try:
        with engine.connect() as connection:
            rows = connection.execute(LIST_RELATIONS, {"schema": settings.schema_name})
            return [tuple(row) for row in rows]
    finally:
        engine.dispose()


def relations_named(settings: ConnectionSettings, name: str) -> int:
    engine = create_engine(settings.to_sqlalchemy_url())
    try:
        with engine.connect() as connection:
            return connection.execute(FIND_RELATION, {"name": name}).scalar_one()
    finally:
        engine.dispose()


def add_derived_nodes(graph: Graph) -> list[str]:
    """Add orders_by_customer (COUNT) and its total_amount AGG variant."""
    nodes = [
        build_derived_node(graph, "orders", "customer_id", max_aggs=1),
        build_derived_node(
            graph,
            "orders",
            "customer_id",
            max_aggs=1,
            count=False,
            agg_columns=["total_amount"],
        ),
        build_derived_node(graph, "complaints", "order_id", max_aggs=1),
    ]
    for node in nodes:
        graph.add_node(node)
    return [node.name for node in nodes]


def test_derived_nodes_are_not_created_in_the_database(
    joins_shop_schema: ConnectionSettings,
) -> None:
    before = list_relations(joins_shop_schema)
    graph = fetch_schema_graph(joins_shop_schema)
    names = add_derived_nodes(graph)
    restored = Graph.from_json(graph.to_json())
    assert [restored.get_node(name).is_derived for name in names] == [True] * 3
    assert list_relations(joins_shop_schema) == before
    for name in names:
        assert relations_named(joins_shop_schema, name) == 0, name


def test_orders_by_customer_builds_from_the_fetched_graph(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    node = build_derived_node(graph, "orders", "customer_id", max_aggs=1)
    assert node.name == "orders_by_customer"
    assert [attribute.name for attribute in node.attributes] == [
        "customer_id",
        "count_orders",
    ]


def test_fetched_key_that_is_not_a_foreign_key_raises(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    with pytest.raises(ValueError, match="not a one-column foreign key"):
        build_derived_node(graph, "orders", "ordered_at", max_aggs=1)
