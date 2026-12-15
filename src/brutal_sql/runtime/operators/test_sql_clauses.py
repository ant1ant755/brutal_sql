"""Tests for adding a condition to a candidate's outer WHERE or HAVING (ANT-96)."""

import pytest

from brutal_sql.runtime import OperatorError
from brutal_sql.runtime.operators import add_condition, is_plain_select

PLAIN = 'SELECT "t"."a"\nFROM "s"."t" AS "t"'
DERIVED_JOIN = (
    'JOIN (SELECT "o"."k" FROM "s"."o" AS "o" WHERE "o"."k" IS NOT NULL '
    'GROUP BY "o"."k") AS "d" ON "d"."k" = "t"."a"'
)


def test_a_new_where_goes_at_the_end_of_a_plain_select() -> None:
    assert add_condition(PLAIN, "WHERE", "x > 1") == PLAIN + "\nWHERE x > 1"


def test_an_existing_outer_where_gets_and() -> None:
    sql = PLAIN + "\nWHERE EXISTS (SELECT 1 FROM u WHERE u.a = t.a)"
    assert add_condition(sql, "WHERE", "x > 1") == sql + " AND x > 1"


def test_a_subquery_where_or_group_by_is_never_used() -> None:
    sql = f"{PLAIN}\n{DERIVED_JOIN}"
    assert add_condition(sql, "WHERE", "x > 1") == sql + "\nWHERE x > 1"
    assert add_condition(sql, "HAVING", "y > 2") == sql + "\nHAVING y > 2"


def test_where_goes_before_group_by_and_having_after_it() -> None:
    sql = PLAIN + '\nGROUP BY "t"."a"'
    assert add_condition(sql, "WHERE", "x > 1").split("\n")[-2:] == [
        "WHERE x > 1",
        'GROUP BY "t"."a"',
    ]
    assert add_condition(sql, "HAVING", "y > 2").endswith('"a"\nHAVING y > 2')


def test_having_goes_before_order_by_and_limit() -> None:
    sql = PLAIN + "\nGROUP BY a\nORDER BY a\nLIMIT 3"
    assert add_condition(sql, "HAVING", "y > 2").split("\n")[-3:] == [
        "HAVING y > 2",
        "ORDER BY a",
        "LIMIT 3",
    ]


def test_is_plain_select() -> None:
    assert is_plain_select(PLAIN)
    assert not is_plain_select("WITH RECURSIVE r AS (SELECT 1)\nSELECT 1")
    with pytest.raises(OperatorError, match="sql must be a string"):
        is_plain_select(None)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("sql", "clause", "condition", "message"),
    [
        (PLAIN, "GROUP BY", "x", "clause must be one of"),
        (PLAIN, "WHERE", "  ", "non-blank"),
        (PLAIN, "WHERE", None, "non-blank"),
        ("WITH r AS (SELECT 1)\nSELECT 1", "WHERE", "x", "plain SELECT"),
    ],
)
def test_bad_input_raises(sql: str, clause: str, condition: str, message: str) -> None:
    with pytest.raises(OperatorError, match=message):
        add_condition(sql, clause, condition)
