"""Tests for the window operator's SQL (ANT-103): values, slot and wrapping."""

import dataclasses

import pytest

from brutal_sql.graph import TableColumn
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators import (
    WindowSpec,
    window_slot,
    window_value,
    wrap_window,
)

SPEC = WindowSpec(
    "running_total", '"t"."m"', '"t"."d"', '"t"."p"', ('"t"."id"',), False
)
SQL = 'SELECT "t"."id"\nFROM "s"."t" AS "t"'
OVER = 'OVER (PARTITION BY "t"."p" ORDER BY "t"."d" ASC NULLS LAST, "t"."id" ASC'


def test_running_total_sums_with_a_rows_frame() -> None:
    assert window_value(SPEC) == (
        'CASE WHEN "t"."d" IS NOT NULL AND "t"."p" IS NOT NULL THEN SUM("t"."m") '
        f"{OVER} ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) END"
    )
    assert SPEC.column == "running_total"


def test_previous_on_a_measure_is_the_difference() -> None:
    spec = dataclasses.replace(SPEC, kind="previous")
    assert window_value(spec).endswith(f'THEN "t"."m" - LAG("t"."m") {OVER}) END')
    assert spec.column == "change_since_previous"


def test_previous_on_a_date_is_days_and_keys_break_ties_in_order() -> None:
    spec = WindowSpec(
        "previous", '"t"."d"', '"t"."d"', None, ('"t"."a"', '"t"."b"'), True
    )
    assert window_value(spec) == (
        'CASE WHEN "t"."d" IS NOT NULL THEN (EXTRACT(EPOCH FROM "t"."d") - '
        'EXTRACT(EPOCH FROM LAG("t"."d") OVER (ORDER BY "t"."d" ASC NULLS LAST, '
        '"t"."a" ASC, "t"."b" ASC))) / 86400 END'
    )
    assert spec.column == "days_since_previous"


@pytest.mark.parametrize(
    "spec",
    [
        dataclasses.replace(SPEC, kind="next"),
        dataclasses.replace(SPEC, keys=()),
        dataclasses.replace(SPEC, target=" "),
        dataclasses.replace(SPEC, partition=""),
        "not a spec",
    ],
)
def test_a_bad_spec_raises(spec: object) -> None:
    with pytest.raises(OperatorError):
        window_value(spec)


def test_window_slot_allows_one_comparison_on_the_windowed_column() -> None:
    slot = window_slot(2, "running_total", ">=")
    assert slot.slot_id == "value2"
    assert slot.column == TableColumn("windowed", "running_total")
    assert slot.operators == (">=",)
    refused = (("rn", ">"), ("running_total", "LIKE"), ("days_since_previous", ">"))
    for column, comparison in refused:
        with pytest.raises(OperatorError):
            window_slot(1, column, comparison)


def test_wrap_window_wraps_and_filters_outside() -> None:
    slot = window_slot(1, "running_total", ">")
    assert wrap_window(SQL, SPEC, slot).split("\n") == [
        "SELECT * FROM (",
        f'SELECT "t"."id", {window_value(SPEC)} AS "running_total"',
        'FROM "s"."t" AS "t"',
        ') AS "windowed"',
        'WHERE "windowed"."running_total" {op1} {value1}',
    ]
    assert wrap_window(SQL, SPEC).endswith(') AS "windowed"')


@pytest.mark.parametrize(
    "sql",
    [
        SQL + "\nORDER BY 1",
        'SELECT SUM(1) OVER () AS "s"\nFROM "s"."t" AS "t"',
        "WITH x AS (SELECT 1) SELECT 1",
    ],
)
def test_wrap_window_refuses_sql_it_cannot_wrap(sql: str) -> None:
    with pytest.raises(OperatorError, match="plain SELECT"):
        wrap_window(sql, SPEC)


def test_wrap_window_refuses_a_slot_of_another_column() -> None:
    with pytest.raises(OperatorError, match="slot must be"):
        wrap_window(SQL, SPEC, window_slot(1, "change_since_previous", ">"))
