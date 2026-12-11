"""Unit tests for the SELECT that rebuilds a derived node (no database)."""

import pytest

from brutal_sql.graph import DerivedSource
from brutal_sql.sql import SqlBuildError, build_derived_select, fill_agg_slots

COUNT_ONLY = DerivedSource("orders", "customer_id", count_column="id")
COUNT_AND_AGG = DerivedSource(
    "orders", "customer_id", count_column="id", agg_columns=("total_amount",)
)
AGG_ONLY = DerivedSource("orders", "customer_id", agg_columns=("total_amount", "tax"))


def test_count_only_summary_groups_by_the_key() -> None:
    assert build_derived_select("shop", COUNT_ONLY) == (
        'SELECT "orders"."customer_id", '
        'COUNT(DISTINCT "orders"."id") AS "count_orders" '
        'FROM "shop"."orders" AS "orders" '
        'WHERE "orders"."customer_id" IS NOT NULL '
        'GROUP BY "orders"."customer_id"'
    )


def test_agg_slot_keeps_its_slot_name_after_the_count() -> None:
    select = build_derived_select("shop", COUNT_AND_AGG)
    assert (
        'COUNT(DISTINCT "orders"."id") AS "count_orders", '
        '{agg1}("orders"."total_amount") AS "agg1" FROM'
    ) in select


def test_agg_only_summary_has_one_slot_per_measure_in_order() -> None:
    select = build_derived_select("shop", AGG_ONLY)
    assert select.startswith(
        'SELECT "orders"."customer_id", {agg1}("orders"."total_amount") AS "agg1", '
        '{agg2}("orders"."tax") AS "agg2" FROM'
    )
    assert "COUNT" not in select


def test_slots_are_filled_by_fill_agg_slots() -> None:
    select = build_derived_select("shop", AGG_ONLY)
    filled = fill_agg_slots(select, {"agg1": "SUM", "agg2": "MAX"})
    assert 'SUM("orders"."total_amount") AS "agg1"' in filled
    assert 'MAX("orders"."tax") AS "agg2"' in filled


def test_null_keys_are_left_out() -> None:
    assert 'WHERE "orders"."customer_id" IS NOT NULL' in build_derived_select(
        "shop", COUNT_ONLY
    )


def test_quotes_inside_names_are_doubled() -> None:
    source = DerivedSource('odd"table', "key", count_column="id")
    assert 'FROM "shop"."odd""table" AS "odd""table"' in build_derived_select(
        "shop", source
    )


@pytest.mark.parametrize("source", [None, "orders", ("orders", "customer_id")])
def test_a_non_derived_source_is_rejected(source: object) -> None:
    with pytest.raises(SqlBuildError, match="not a DerivedSource"):
        build_derived_select("shop", source)  # type: ignore[arg-type]


@pytest.mark.parametrize("schema", ["", None, 3])
def test_an_invalid_schema_name_is_rejected(schema: object) -> None:
    with pytest.raises(SqlBuildError, match="identifier"):
        build_derived_select(schema, COUNT_ONLY)  # type: ignore[arg-type]
