"""Tests for the ordering helpers of sql_clauses (ANT-98)."""

import pytest

from brutal_sql.runtime import OperatorError
from brutal_sql.runtime.operators import (
    add_order_limit,
    has_ordering,
    require_direction,
    require_row_count,
)
from brutal_sql.runtime.operators.sql_clauses import BIGINT_MAX

PLAIN = 'SELECT "orders"."id"\nFROM "shop"."orders" AS "orders"'
ORDERED_AT = '"orders"."ordered_at"'


def test_add_order_limit_appends_order_by_and_fetch_with_ties() -> None:
    sql = add_order_limit(PLAIN, ORDERED_AT, "DESC", 2)
    assert sql.split("\n")[2:] == [
        'ORDER BY "orders"."ordered_at" DESC NULLS LAST',
        "FETCH FIRST 2 ROWS WITH TIES",
    ]


def test_add_order_limit_goes_after_group_by_and_having() -> None:
    grouped = f'{PLAIN}\nGROUP BY "orders"."id"\nHAVING COUNT(*) > 1'
    sql = add_order_limit(grouped, "COUNT(*)", "ASC", 1)
    assert sql.split("\n")[-2:] == [
        "ORDER BY COUNT(*) ASC NULLS LAST",
        "FETCH FIRST 1 ROWS WITH TIES",
    ]


def test_has_ordering_reads_outer_lines_only() -> None:
    inner = 'SELECT "a"."id"\nFROM (SELECT 1 ORDER BY 1 LIMIT 1) AS "a"'
    assert has_ordering(PLAIN) is False
    assert has_ordering(inner) is False
    assert has_ordering(f"{PLAIN}\nLIMIT 5") is True
    assert has_ordering(f"{PLAIN}\nORDER BY 1") is True
    assert has_ordering(f"{PLAIN}\nFETCH FIRST 1 ROWS ONLY") is True


@pytest.mark.parametrize("direction", ["ASC", "DESC"])
def test_require_direction_accepts_asc_and_desc(direction: str) -> None:
    assert require_direction(direction) == direction


@pytest.mark.parametrize(
    "direction", ["asc", "desc", "DESC; DROP TABLE x", "", None, 1, "UP"]
)
def test_require_direction_refuses_anything_else(direction: object) -> None:
    with pytest.raises(OperatorError, match="direction must be one of"):
        require_direction(direction)


@pytest.mark.parametrize("n", [1, 3, BIGINT_MAX])
def test_require_row_count_accepts_whole_numbers_from_1(n: int) -> None:
    assert require_row_count(n) == n


@pytest.mark.parametrize("n", [0, -1, BIGINT_MAX + 1, True, 2.0, "2", None])
def test_require_row_count_refuses_others(n: object) -> None:
    with pytest.raises(OperatorError, match="n must be a whole number"):
        require_row_count(n)


def test_add_order_limit_refuses_bad_input() -> None:
    with pytest.raises(OperatorError, match="n must be a whole number"):
        add_order_limit(PLAIN, ORDERED_AT, "DESC", 0)
    with pytest.raises(OperatorError, match="direction"):
        add_order_limit(PLAIN, ORDERED_AT, "sideways", 1)
    with pytest.raises(OperatorError, match="expression"):
        add_order_limit(PLAIN, " ", "DESC", 1)


def test_add_order_limit_refuses_sorted_or_wrapped_sql() -> None:
    with pytest.raises(OperatorError, match="plain SELECT with no ordering"):
        add_order_limit(f"{PLAIN}\nLIMIT 5", ORDERED_AT, "DESC", 1)
    with pytest.raises(OperatorError, match="plain SELECT with no ordering"):
        add_order_limit(f"WITH x AS (SELECT 1)\n{PLAIN}", ORDERED_AT, "DESC", 1)
    with pytest.raises(OperatorError, match="sql must be a string"):
        has_ordering(None)  # type: ignore[arg-type]
