"""Tests for the recursive SQL of a self-reference (ANT-89), no database."""

import pytest

from brutal_sql.graph import MirrorSource, RecursiveDirection
from brutal_sql.sql import (
    DEFAULT_MAX_DEPTH,
    MAX_RECURSION_DEPTH,
    SqlBuildError,
    build_recursive_sql,
    recursive_output_columns,
)
from brutal_sql.sql.value_slot_sql import MARKER_PATTERN

SOURCE = MirrorSource("employee", "manager_id", "id", (("name", "name"), ("id", "id")))
BELOW = RecursiveDirection.BELOW
ABOVE = RecursiveDirection.ABOVE


def lines(direction: RecursiveDirection, max_depth: int = DEFAULT_MAX_DEPTH) -> list:
    return build_recursive_sql("staff", SOURCE, direction, max_depth).split("\n")


def test_default_max_depth_is_20() -> None:
    assert DEFAULT_MAX_DEPTH == 20
    assert 'WHERE "under_root"."depth" < 20' in lines(BELOW)


def test_below_starts_at_the_rows_reporting_to_the_value() -> None:
    sql = lines(BELOW)
    assert sql[0] == 'WITH RECURSIVE "under_root" ("node_key", "depth") AS ('
    assert sql[1] == 'SELECT "employee"."id", 1'
    assert sql[2] == 'FROM "staff"."employee" AS "employee"'
    assert sql[3] == 'WHERE "employee"."manager_id" {op1} {value1}'
    assert sql[4] == "UNION ALL"
    assert sql[7] == (
        'JOIN "under_root" ON "employee"."manager_id" = "under_root"."node_key"'
    )


def test_above_starts_at_the_manager_of_the_value() -> None:
    sql = lines(ABOVE)
    assert sql[0] == 'WITH RECURSIVE "above_root" ("node_key", "depth") AS ('
    assert sql[1] == 'SELECT "employee"."manager_id", 1'
    assert sql[3] == (
        'WHERE "employee"."id" {op1} {value1} AND "employee"."manager_id" IS NOT NULL'
    )
    assert sql[7] == 'JOIN "above_root" ON "employee"."id" = "above_root"."node_key"'


@pytest.mark.parametrize("direction", list(RecursiveDirection))
def test_final_select_reads_each_row_once_by_key(
    direction: RecursiveDirection,
) -> None:
    cte = '"under_root"' if direction is BELOW else '"above_root"'
    sql = lines(direction)
    assert sql[-3] == 'SELECT "employee"."id", "employee"."name"'
    assert sql[-1] == (f'WHERE "employee"."id" IN (SELECT {cte}."node_key" FROM {cte})')
    assert "DISTINCT" not in "\n".join(sql)


@pytest.mark.parametrize("direction", list(RecursiveDirection))
def test_one_op_and_one_value_marker(direction: RecursiveDirection) -> None:
    sql = build_recursive_sql("staff", SOURCE, direction)
    assert MARKER_PATTERN.findall(sql) == ["op1", "value1"]


@pytest.mark.parametrize("max_depth", [1, 5, MAX_RECURSION_DEPTH])
def test_max_depth_guards_the_recursive_step(max_depth: int) -> None:
    sql = "\n".join(lines(BELOW, max_depth))
    assert f'"depth" < {max_depth}' in sql
    assert '"under_root"."depth" + 1' in sql


def test_names_are_quoted() -> None:
    source = MirrorSource('we"ird', "boss", "key", (("key", "key"),))
    sql = build_recursive_sql('my"schema', source, BELOW)
    assert 'FROM "my""schema"."we""ird" AS "we""ird"' in sql


def test_output_columns_put_the_key_first() -> None:
    assert recursive_output_columns(SOURCE) == ["id", "name"]


def test_output_columns_reject_a_non_source() -> None:
    with pytest.raises(SqlBuildError):
        recursive_output_columns("employee")


@pytest.mark.parametrize("max_depth", [0, -1, True, 2.0, "20", None])
def test_bad_max_depth_is_rejected(max_depth: object) -> None:
    with pytest.raises(SqlBuildError, match="max_depth"):
        build_recursive_sql("staff", SOURCE, BELOW, max_depth)


@pytest.mark.parametrize("direction", ["below", None, 1])
def test_bad_direction_is_rejected(direction: object) -> None:
    with pytest.raises(SqlBuildError, match="RecursiveDirection"):
        build_recursive_sql("staff", SOURCE, direction)


@pytest.mark.parametrize("schema", ["", "  ", None])
def test_blank_schema_is_rejected(schema: object) -> None:
    with pytest.raises(SqlBuildError, match="schema"):
        build_recursive_sql(schema, SOURCE, BELOW)


def test_non_source_is_rejected() -> None:
    with pytest.raises(SqlBuildError, match="MirrorSource"):
        build_recursive_sql("staff", object(), ABOVE)


class FormatsAsSql(int):
    """An int subclass that formats itself as SQL text."""

    def __format__(self, spec: str) -> str:
        return "1) SELECT pg_sleep(1) --"


def test_int_subclass_is_rejected_so_it_cannot_write_sql() -> None:
    with pytest.raises(SqlBuildError, match="plain int") as caught:
        build_recursive_sql("staff", SOURCE, BELOW, FormatsAsSql(5))
    assert "pg_sleep" not in str(caught.value), "the error repeats the value"


@pytest.mark.parametrize("max_depth", [MAX_RECURSION_DEPTH + 1, 10**9])
def test_max_depth_above_the_limit_is_rejected_without_echo(max_depth: int) -> None:
    with pytest.raises(SqlBuildError, match="from 1 to") as caught:
        build_recursive_sql("staff", SOURCE, ABOVE, max_depth)
    assert str(max_depth) not in str(caught.value), "the error repeats the value"


def test_the_limit_is_100() -> None:
    assert MAX_RECURSION_DEPTH == 100
    assert '"depth" < 100' in build_recursive_sql("staff", SOURCE, ABOVE, 100)
