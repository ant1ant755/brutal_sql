"""Definition of done for ANT-37: self-join SEMI, employees who have a manager.

Tests only. The employee self-foreign key gives one SEMI query through the
managers mirror; managers SEMI employee is never generated because every row
of the mirror has a report. Never skipped: start the database with
`docker compose up -d`.
"""

from collections import Counter

import pytest
from sqlalchemy import Connection

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import fetch_schema_graph
from brutal_sql.graph import JoinTree, find_spanning_trees, generate_semi_variants
from brutal_sql.graph.test_semi_variants import semi_edges
from brutal_sql.sql import build_join_sql
from brutal_sql.sql.test_join_builder_postgres import shop_connection  # noqa: F401

pytestmark = pytest.mark.postgres


def self_join_semi_variants(settings: ConnectionSettings) -> list[JoinTree]:
    """Return every SEMI variant of the {employee, managers} tree."""
    graph = fetch_schema_graph(settings)
    tree = find_spanning_trees(graph, ["employee", "managers"])[0]
    return generate_semi_variants(graph, tree)


def test_employee_semi_managers_is_the_only_variant(
    joins_shop_schema: ConnectionSettings,
) -> None:
    variants = self_join_semi_variants(joins_shop_schema)
    assert [(v.root, semi_edges(v)) for v in variants] == [
        ("employee", [("employee", "managers")])
    ]
    assert variants[0].edges[0].wrapped


def test_no_managers_rooted_semi_variant_exists(
    joins_shop_schema: ConnectionSettings,
) -> None:
    variants = self_join_semi_variants(joins_shop_schema)
    assert variants
    assert all(variant.root != "managers" for variant in variants)


def test_mirror_is_the_derived_table_inside_exists(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    sql = build_join_sql(graph, self_join_semi_variants(joins_shop_schema)[0])
    assert "WHERE EXISTS (SELECT 1 FROM (SELECT DISTINCT m." in sql
    assert ') AS "managers" WHERE "managers"."id" = "employee"."manager_id")' in sql
    assert "NOT EXISTS" not in sql
    assert '"managers".' not in sql.split("\n")[0]


def test_employees_who_have_a_manager_are_everyone_but_the_top(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    sql = build_join_sql(graph, self_join_semi_variants(joins_shop_schema)[0])
    rows = shop_connection.exec_driver_sql(sql).mappings().fetchall()
    # Seed: Ada (top, no manager), Grace -> Ada, Linus -> Grace.
    names = Counter(row["name"] for row in rows)
    assert names == Counter({"Grace": 1, "Linus": 1})
    assert all(row["manager_id"] is not None for row in rows)
