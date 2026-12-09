"""Tests for the derived node definition on its own (no graph, no database)."""

import pytest

from brutal_sql.graph import DerivedSource, GraphError


def test_count_only_definition_has_key_and_count_columns() -> None:
    definition = DerivedSource("orders", "customer_id", "id")
    assert definition.name == "orders_by_customer"
    assert definition.column_names == ["customer_id", "count_orders"]
    assert definition.item_count == 1
    assert definition.agg_slots == ()
    assert definition.key_is_not_null is True


def test_agg_slots_are_numbered_in_column_order() -> None:
    definition = DerivedSource("orders", "customer_id", None, ("total", "tax"))
    assert definition.agg_slots == (("agg1", "total"), ("agg2", "tax"))
    assert definition.column_names == ["customer_id", "agg1", "agg2"]
    assert definition.name == "orders_by_customer__total__tax"
    assert definition.count_output_column is None


@pytest.mark.parametrize(
    ("key", "name"),
    [
        ("order_id", "complaints_by_order"),
        ("billing_address_id", "complaints_by_billing_address"),
        ("owner", "complaints_by_owner"),
        ("_id", "complaints_by__id"),
    ],
)
def test_name_drops_a_trailing_id_from_the_key(key: str, name: str) -> None:
    assert DerivedSource("complaints", key, "id").name == name


def test_definitions_are_equal_by_value() -> None:
    assert DerivedSource("orders", "customer_id", "id") == DerivedSource(
        "orders", "customer_id", "id"
    )


def test_no_aggregate_item_raises() -> None:
    with pytest.raises(GraphError, match="at least one aggregate item"):
        DerivedSource("orders", "customer_id")


@pytest.mark.parametrize(
    ("source", "key", "count"),
    [("", "customer_id", "id"), ("orders", " ", "id"), ("orders", "k", "")],
)
def test_blank_names_raise(source: str, key: str, count: str) -> None:
    with pytest.raises(GraphError, match="non-blank"):
        DerivedSource(source, key, count)


def test_agg_columns_must_be_a_tuple() -> None:
    with pytest.raises(GraphError, match="must be a tuple"):
        DerivedSource("orders", "customer_id", None, ["total"])  # type: ignore


def test_repeated_agg_column_raises() -> None:
    with pytest.raises(GraphError, match="repeats a column"):
        DerivedSource("orders", "customer_id", None, ("total", "total"))


def test_key_named_like_an_output_column_raises() -> None:
    with pytest.raises(GraphError, match="repeats a column name"):
        DerivedSource("orders", "agg1", None, ("total",))
