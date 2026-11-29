"""Definition of done for ANT-42: no RIGHT, FULL OUTER or CROSS joins.

Builds the SQL of every generated join tree of joins_shop, the employee
self-join trees included, and checks it has none of the excluded join forms.
Never skipped: start the database with `docker compose up -d`.
"""

import re

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import fetch_schema_graph, find_all_join_trees
from brutal_sql.graph import JoinType, generate_join_variants
from brutal_sql.sql import build_join_sql

pytestmark = pytest.mark.postgres

QUOTED_IDENTIFIER = re.compile(r'"(?:[^"]|"")*"')
FORBIDDEN_WORDS = ("RIGHT", "FULL", "CROSS")


def excluded_join_problems(sql: str) -> list[str]:
    """Return what is wrong with sql: excluded join words or a JOIN with no ON.

    Quoted identifiers are removed first, so a table named "cross" is fine.
    """
    words = re.findall(r"\b[A-Z]+\b", QUOTED_IDENTIFIER.sub('""', sql))
    problems = [f"uses {word}" for word in FORBIDDEN_WORDS if word in words]
    joins, ons = words.count("JOIN"), words.count("ON")
    if joins != ons:
        problems.append(f"{joins} JOIN but {ons} ON")
    return problems


@pytest.mark.parametrize(
    ("sql", "problem"),
    [
        ('SELECT 1 FROM "a" RIGHT JOIN "b" ON x', "uses RIGHT"),
        ('SELECT 1 FROM "a" FULL OUTER JOIN "b" ON x', "uses FULL"),
        ('SELECT 1 FROM "a" CROSS JOIN "b"', "uses CROSS"),
        ('SELECT 1 FROM "a" JOIN "b"', "1 JOIN but 0 ON"),
    ],
)
def test_the_check_catches_each_excluded_form(sql: str, problem: str) -> None:
    assert problem in excluded_join_problems(sql)


def test_the_check_ignores_quoted_names() -> None:
    sql = 'SELECT "cross"."full" FROM "s"."cross" AS "right" JOIN "b" ON x'
    assert excluded_join_problems(sql) == []


def test_join_type_has_no_excluded_member() -> None:
    assert {member.name for member in JoinType} == {"INNER", "LEFT", "ANTI", "SEMI"}


def test_no_generated_tree_uses_an_excluded_join(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    checked, self_join_trees = 0, 0
    for tree in find_all_join_trees(graph, 5):
        for variant in generate_join_variants(graph, tree):
            sql = build_join_sql(graph, variant)
            assert excluded_join_problems(sql) == [], sql
            checked += 1
            self_join_trees += "managers" in variant.tables
    assert checked > 500 and self_join_trees > 0
