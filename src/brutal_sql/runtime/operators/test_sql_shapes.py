"""Tests for the SQL shapes the operators accept and LEFT JOIN sides (ANT-96)."""

import pytest

from brutal_sql.runtime import OperatorError
from brutal_sql.runtime.operators import is_plain_select, left_joined_tables

PLAIN = 'SELECT "t"."a"\nFROM "s"."t" AS "t"'


@pytest.mark.parametrize(
    "sql",
    [
        PLAIN + '\nUNION\nSELECT "u"."a"\nFROM "s"."u" AS "u"',
        PLAIN + "\nEXCEPT\nSELECT 1",
        "SELECT *\nFROM (\n" + PLAIN + "\n) AS t",
        "SELECT * FROM (\n" + PLAIN + "\n) AS t",
    ],
)
def test_set_operations_and_wrapped_queries_are_not_plain(sql: str) -> None:
    assert not is_plain_select(sql)


def test_one_line_subqueries_keep_a_select_plain() -> None:
    sql = PLAIN + '\nJOIN (SELECT "o"."k" FROM "s"."o" AS "o") AS "d" ON "d"."k" = 1'
    assert is_plain_select(sql)


def test_left_joined_tables_include_bracketed_joins() -> None:
    sql = (
        PLAIN + '\nLEFT JOIN ("s"."orders" AS "orders" JOIN "s"."items" AS "items" '
        'ON "items"."o" = "orders"."id") ON "orders"."c" = "t"."a"'
        '\nJOIN "s"."x" AS "x" ON "x"."a" = "t"."a"'
    )
    assert left_joined_tables(sql) == {"orders", "items"}


def test_left_joined_tables_leave_out_subquery_aliases() -> None:
    sql = (
        PLAIN + '\nLEFT JOIN (SELECT "o"."k" FROM "s"."orders" AS "orders" '
        'WHERE "o"."n" IN (SELECT 1)) AS "by_t" ON "by_t"."k" = "t"."a"'
    )
    assert left_joined_tables(sql) == {"by_t"}


def test_no_left_join_gives_no_tables() -> None:
    assert left_joined_tables(PLAIN + '\nJOIN "s"."u" AS "u" ON 1 = 1') == set()
    with pytest.raises(OperatorError, match="sql must be a string"):
        left_joined_tables(None)  # type: ignore[arg-type]
