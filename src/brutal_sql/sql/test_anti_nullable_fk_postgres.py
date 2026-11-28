"""Definition of done for ANT-30: ANTI join from a nullable foreign key.

complaints.order_id is nullable, so complaints ANTI orders keeps the
complaints that are not about any order. A NOT NULL referencing side (e.g.
order_items -> products) is never ANTI, since that would always be empty.
Never skipped: start the database with `docker compose up -d`.
"""

import pytest
from sqlalchemy import Connection

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import fetch_schema_graph, find_all_join_trees
from brutal_sql.flow.test_join_subsets_postgres import shop_without_employee
from brutal_sql.graph import (
    EdgeType,
    Graph,
    JoinType,
    TreeEdge,
    generate_anti_variants,
)
from brutal_sql.graph.test_anti_variants import anti_edges
from brutal_sql.sql import build_join_sql
from brutal_sql.sql.test_anti_join_sql_postgres import anti_variant
from brutal_sql.sql.test_join_builder_postgres import shop_connection  # noqa: F401

pytestmark = pytest.mark.postgres


def walks_from_the_referencing_side(graph: Graph, edge: TreeEdge) -> bool:
    """True when the edge's parent holds the foreign key (a forward edge)."""
    parent = graph.get_node(edge.parent_table)
    return any(
        candidate.edge_id == edge.edge_id
        and candidate.target_table == edge.child_table
        and candidate.edge_type == EdgeType.FORWARD
        for candidate in parent.edges
    )


def is_nullable(graph: Graph, edge: TreeEdge) -> bool:
    """True when the foreign key behind the edge can be NULL."""
    parent = graph.get_node(edge.parent_table)
    return any(
        candidate.edge_id == edge.edge_id and candidate.nullable
        for candidate in parent.edges
    )


def test_complaints_anti_orders_keeps_the_complaint_with_no_order(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    variant = anti_variant(graph, "complaints", "orders")
    sql = build_join_sql(graph, variant)
    assert "NOT EXISTS" in sql
    rows = shop_connection.exec_driver_sql(sql).mappings().fetchall()
    assert [row["id"] for row in rows] == [1001]
    assert rows[0]["order_id"] is None


def test_order_items_anti_products_is_never_generated(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    directions = {
        anti_edges(variant)[0]
        for tree in find_all_join_trees(graph, 5)
        for variant in generate_anti_variants(graph, tree)
    }
    assert ("complaints", "orders") in directions
    assert ("order_items", "products") not in directions


def test_no_anti_variant_from_a_not_null_referencing_side(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    checked = 0
    for tree in find_all_join_trees(graph, 5):
        for variant in generate_anti_variants(graph, tree):
            for edge in variant.edges:
                if edge.join_type is not JoinType.ANTI:
                    continue
                if walks_from_the_referencing_side(graph, edge):
                    assert is_nullable(graph, edge), edge
                checked += 1
    assert checked > 0
