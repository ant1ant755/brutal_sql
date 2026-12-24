"""ANT-126: has_group_by finds the outer GROUP BY line only."""

import pytest

from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators.sql_clauses import has_group_by

FROM = 'FROM "shop"."orders" AS "orders"'


def test_an_outer_group_by_line_is_found() -> None:
    sql = f'SELECT "orders"."status", COUNT(*)\n{FROM}\nGROUP BY "orders"."status"'
    assert has_group_by(sql)


@pytest.mark.parametrize(
    "sql",
    [
        f'SELECT COUNT(DISTINCT "orders"."id") AS "count_orders"\n{FROM}',
        f'SELECT "orders"."id"\n{FROM}\nWHERE "orders"."note" = \'GROUP BY\'',
        'SELECT "t"."n"\nFROM (SELECT 1 AS n FROM x GROUP BY y) AS "t"',
        f'SELECT "orders"."group by"\n{FROM}',
        "",
    ],
)
def test_no_outer_group_by_line_is_false(sql: str) -> None:
    assert not has_group_by(sql)


@pytest.mark.parametrize("sql", [None, 3, ["GROUP BY x"]])
def test_has_group_by_refuses_what_is_not_a_string(sql: object) -> None:
    with pytest.raises(OperatorError, match="sql must be a string"):
        has_group_by(sql)  # type: ignore[arg-type]
