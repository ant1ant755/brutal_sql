"""Definition of done for ANT-28: employee LEFT JOIN managers on joins_shop.

The self-referencing employee.manager_id is nullable, so every employee is
kept, with their manager's details when they have one. Never skipped: start
the database with `docker compose up -d`.
"""

import pytest
from sqlalchemy import Connection

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import fetch_schema_graph
from brutal_sql.graph import (
    Graph,
    JoinTree,
    JoinType,
    TreeEdge,
    find_spanning_trees,
    generate_left_variants,
    is_tree_edge_outer_eligible,
)
from brutal_sql.sql import build_join_sql
from brutal_sql.sql.test_join_builder_postgres import shop_connection  # noqa: F401

pytestmark = pytest.mark.postgres

MANAGER_KEY = "employee_manager_id_fkey"


def self_join_tree(graph: Graph) -> JoinTree:
    """Return the inner employee -> managers tree."""
    return find_spanning_trees(graph, ["employee", "managers"])[0]


def all_left_variants(graph: Graph) -> list[JoinTree]:
    """Return every LEFT variant of the self-join, in every keyword combination."""
    tree = self_join_tree(graph)
    return [
        variant
        for nested in (False, True)
        for bracketed in (False, True)
        for variant in generate_left_variants(
            graph, tree, nested_left=nested, bracketed_left=bracketed
        )
    ]


def employee_manager_pairs(
    connection: Connection, sql: str
) -> set[tuple[str, str | None]]:
    """Run sql and return (employee name, manager name) for each row."""
    result = connection.exec_driver_sql(sql)
    keys = list(result.keys())
    # Columns: employee (id, name, manager_id), then managers (name, id).
    employee_name = keys.index("name")
    manager_name = len(keys) - 1 - keys[::-1].index("name")
    return {(row[employee_name], row[manager_name]) for row in result.fetchall()}


def test_rule_marks_employee_to_managers_eligible_and_not_the_reverse(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    assert is_tree_edge_outer_eligible(
        graph, TreeEdge(MANAGER_KEY, "employee", "managers")
    )
    assert not is_tree_edge_outer_eligible(
        graph, TreeEdge(MANAGER_KEY, "managers", "employee")
    )


def test_employee_left_managers_is_generated_and_written_with_the_mirror(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    variants = generate_left_variants(graph, self_join_tree(graph))
    assert [(v.root, v.edges[0].join_type) for v in variants] == [
        ("employee", JoinType.LEFT)
    ]
    sql = build_join_sql(graph, variants[0])
    assert 'LEFT JOIN (SELECT DISTINCT m."' in sql
    assert 'AS "managers" ON "managers"."id" = "employee"."manager_id"' in sql


def test_top_level_employee_is_kept_with_null_manager_columns(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    variant = generate_left_variants(graph, self_join_tree(graph))[0]
    pairs = employee_manager_pairs(shop_connection, build_join_sql(graph, variant))
    assert pairs == {("Ada", None), ("Grace", "Ada"), ("Linus", "Grace")}


def test_inner_self_join_still_drops_the_top_level_employee(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    sql = build_join_sql(graph, self_join_tree(graph))
    pairs = employee_manager_pairs(shop_connection, sql)
    assert pairs == {("Grace", "Ada"), ("Linus", "Grace")}
    assert "Ada" not in {employee for employee, _ in pairs}


def test_no_managers_rooted_left_variant_exists(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    variants = all_left_variants(graph)
    assert variants
    assert all(variant.root == "employee" for variant in variants)
