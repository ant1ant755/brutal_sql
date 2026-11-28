"""Definition of done for ANT-33: employees with no manager (self-join ANTI).

employee ANTI managers keeps the employees whose manager_id points at no
manager: the top-level employee. managers ANTI employee is never generated,
since the mirror holds only referenced rows and every manager has a report.
Never skipped: start the database with `docker compose up -d`.
"""

import pytest
from sqlalchemy import Connection

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import fetch_schema_graph
from brutal_sql.graph import JoinTree, find_spanning_trees, generate_anti_variants
from brutal_sql.graph.test_anti_variants import anti_edges
from brutal_sql.sql import build_join_sql
from brutal_sql.sql.test_join_builder_postgres import shop_connection  # noqa: F401

pytestmark = pytest.mark.postgres


def self_join_anti_variants(settings: ConnectionSettings) -> list[JoinTree]:
    """Return every ANTI variant of the {employee, managers} tree."""
    graph = fetch_schema_graph(settings)
    tree = find_spanning_trees(graph, ["employee", "managers"])[0]
    return generate_anti_variants(graph, tree)


def test_employee_anti_managers_is_the_only_variant(
    joins_shop_schema: ConnectionSettings,
) -> None:
    variants = self_join_anti_variants(joins_shop_schema)
    assert [(v.root, anti_edges(v)) for v in variants] == [
        ("employee", [("employee", "managers")])
    ]


def test_mirror_is_the_derived_table_inside_not_exists(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    variant = self_join_anti_variants(joins_shop_schema)[0]
    sql = build_join_sql(graph, variant)
    assert "WHERE NOT EXISTS (SELECT 1 FROM (SELECT DISTINCT m." in sql
    assert ') AS "managers" WHERE "managers"."id" = "employee"."manager_id")' in sql
    assert '"managers".' not in sql.split("\n")[0]


def test_employees_with_no_manager_is_the_top_level_employee(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    variant = self_join_anti_variants(joins_shop_schema)[0]
    sql = build_join_sql(graph, variant)
    rows = shop_connection.exec_driver_sql(sql).mappings().fetchall()
    assert [(row["id"], row["name"]) for row in rows] == [(1, "Ada")]
    assert rows[0]["manager_id"] is None


def test_no_managers_rooted_anti_variant_exists(
    joins_shop_schema: ConnectionSettings,
) -> None:
    variants = self_join_anti_variants(joins_shop_schema)
    assert variants
    assert all(variant.root != "managers" for variant in variants)
