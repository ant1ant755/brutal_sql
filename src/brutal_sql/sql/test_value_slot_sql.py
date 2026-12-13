"""Unit tests for value-slot SQL templates and fill_value_slots (no database)."""

from dataclasses import replace
from datetime import date

import pytest

from brutal_sql.graph import (
    JoinType,
    TableColumn,
    ValueSlot,
    ValueSlotVariant,
    ValueType,
    generate_derived_nodes,
    value_slot_variants,
)
from brutal_sql.graph.test_derived_tree_caps import base_shop, extended_shop
from brutal_sql.sql import (
    FilledQuery,
    SqlBuildError,
    ValueSlotTemplate,
    build_join_sql,
    build_value_slot_sql,
    fill_agg_slots,
    fill_value_slots,
)
from brutal_sql.sql.test_derived_join_sql import SUMMARY, WHERE, customer_summary_tree

COUNT_COLUMN = TableColumn("orders_by_customer", "count_orders")
CONDITION = '"orders_by_customer"."count_orders" {op1} {value1}'
BOTH_NODE = "orders_by_customer__count__total_amount"


def count_template() -> ValueSlotTemplate:
    """The template of customer SEMI orders_by_customer, slot on count_orders."""
    graph = extended_shop()
    tree = customer_summary_tree(graph, JoinType.SEMI)
    return build_value_slot_sql(graph, value_slot_variants(graph, tree)[0])


def text_template(sql: str) -> ValueSlotTemplate:
    """A hand-made template with one text slot (no builder makes these yet)."""
    slot = ValueSlot("value1", TableColumn("customer", "name"), ValueType.TEXT)
    return ValueSlotTemplate(sql, (slot,))


def test_the_comparison_sits_inside_the_exists_after_the_join_condition() -> None:
    template = count_template()
    lines = template.sql.split("\n")
    assert lines[1:] == [
        'FROM "shop"."customer" AS "customer"',
        f"WHERE EXISTS (SELECT 1 FROM {SUMMARY} {WHERE} AND {CONDITION})",
    ]
    assert template.value_slots == (ValueSlot("value1", COUNT_COLUMN),)


def test_without_conditions_the_join_sql_is_unchanged() -> None:
    graph = extended_shop()
    tree = customer_summary_tree(graph, JoinType.SEMI)
    plain = build_join_sql(graph, tree)
    assert build_join_sql(graph, tree, exists_conditions={}) == plain
    assert "{op1}" not in plain


def test_fill_puts_the_operator_in_the_sql_and_the_value_in_parameters() -> None:
    filled = fill_value_slots(count_template(), {"op1": ">", "value1": 3})
    assert isinstance(filled, FilledQuery)
    assert '"count_orders" > %(value1)s)' in filled.sql
    assert filled.parameters == {"value1": 3}
    assert "> 3" not in filled.sql and "{" not in filled.sql


@pytest.mark.parametrize("operator", [">", ">=", "<", "<=", "=", "<>"])
def test_every_allowed_operator_is_filled(operator: str) -> None:
    filled = fill_value_slots(count_template(), {"op1": operator, "value1": 2})
    assert f'"count_orders" {operator} %(value1)s' in filled.sql


@pytest.mark.parametrize("operator", ["!=", "LIKE", "> 1 OR 1=1 --", 1, None])
def test_an_operator_not_in_the_list_is_rejected(operator: object) -> None:
    with pytest.raises(SqlBuildError, match="op1 operator is not allowed"):
        fill_value_slots(count_template(), {"op1": operator, "value1": 2})


def test_an_operator_the_slot_does_not_allow_is_rejected() -> None:
    equals_only = ValueSlot("value1", COUNT_COLUMN, operators=("=",))
    template = replace(count_template(), value_slots=(equals_only,))
    assert fill_value_slots(template, {"op1": "=", "value1": 2}).parameters
    with pytest.raises(SqlBuildError, match="must be one of =$"):
        fill_value_slots(template, {"op1": ">", "value1": 2})


def test_a_rejected_operator_is_not_repeated_in_the_message() -> None:
    operator = "> 1 OR name='secret'"
    with pytest.raises(SqlBuildError) as caught:
        fill_value_slots(count_template(), {"op1": operator, "value1": 2})
    message = str(caught.value)
    assert "secret" not in message, "the message must not echo the operator"
    assert "OR" not in message, "the message must not echo the operator"


@pytest.mark.parametrize("value", ["3", "1; DROP TABLE customer", True, None, 2j])
def test_a_value_of_the_wrong_type_is_rejected(value: object) -> None:
    with pytest.raises(SqlBuildError, match="needs a number value") as caught:
        fill_value_slots(count_template(), {"op1": ">", "value1": value})
    assert "DROP" not in str(caught.value), "the message must not echo the value"


@pytest.mark.parametrize(
    "values, message",
    [
        ({"op1": ">"}, "no entry for slot.*value1"),
        ({"value1": 3}, "no entry for slot.*op1"),
        ({}, "no entry"),
        ({"op1": ">", "value1": 3, "value2": 4}, "1 entry.*lacks.*op1, value1$"),
    ],
)
def test_a_missing_or_extra_slot_is_rejected(values: dict, message: str) -> None:
    with pytest.raises(SqlBuildError, match=message):
        fill_value_slots(count_template(), values)


def test_fill_needs_a_template_and_a_mapping() -> None:
    with pytest.raises(SqlBuildError, match="not a ValueSlotTemplate"):
        fill_value_slots(count_template().sql, {"op1": ">", "value1": 3})
    with pytest.raises(SqlBuildError, match="must be a mapping, got a list"):
        fill_value_slots(count_template(), [("op1", ">")])


def test_a_non_mapping_or_unknown_key_is_not_repeated_in_the_message() -> None:
    secret = "hunter2-value"
    with pytest.raises(SqlBuildError) as caught:
        fill_value_slots(count_template(), [("value1", secret)])
    assert secret not in str(caught.value), "the message must not echo the input"
    values = {"op1": ">", "value1": 3, secret: 4}
    with pytest.raises(SqlBuildError) as caught:
        fill_value_slots(count_template(), values)
    assert secret not in str(caught.value), "the message must not echo a key"


def test_a_text_value_with_quotes_never_reaches_the_sql() -> None:
    template = text_template('SELECT 1 WHERE "customer"."name" {op1} {value1}')
    value = "O'Brien'); DROP TABLE customer; --"
    filled = fill_value_slots(template, {"op1": "=", "value1": value})
    assert filled.sql == 'SELECT 1 WHERE "customer"."name" = %(value1)s'
    assert filled.parameters == {"value1": value}


def test_a_date_slot_takes_a_date_as_a_parameter() -> None:
    slot = ValueSlot("value1", TableColumn("orders", "order_date"), ValueType.DATE)
    template = ValueSlotTemplate('"orders"."order_date" {op1} {value1}', (slot,))
    filled = fill_value_slots(template, {"op1": ">=", "value1": date(2026, 1, 1)})
    assert filled.parameters == {"value1": date(2026, 1, 1)}
    with pytest.raises(SqlBuildError, match="needs a date value"):
        fill_value_slots(template, {"op1": ">=", "value1": "2026-01-01"})


def test_a_percent_sign_in_the_sql_is_doubled_for_the_driver() -> None:
    template = text_template(
        'SELECT 1 AS "100%" WHERE "customer"."name" {op1} {value1}'
    )
    filled = fill_value_slots(template, {"op1": "<>", "value1": "x"})
    assert filled.sql == 'SELECT 1 AS "100%%" WHERE "customer"."name" <> %(value1)s'


def test_agg_and_value_slots_fill_in_either_order() -> None:
    graph = generate_derived_nodes(base_shop(), 2)
    tree = customer_summary_tree(graph, JoinType.SEMI, BOTH_NODE)
    template = build_value_slot_sql(graph, value_slot_variants(graph, tree)[1])
    values, functions = {"op1": "<", "value1": 2.5}, {"agg1": "MAX"}
    agg_first = fill_value_slots(
        replace(template, sql=fill_agg_slots(template.sql, functions)), values
    )
    value_first = fill_value_slots(template, values)
    value_first = replace(value_first, sql=fill_agg_slots(value_first.sql, functions))
    assert agg_first == value_first
    assert f'"{BOTH_NODE}"."agg1" < %(value1)s' in agg_first.sql
    assert 'MAX("orders"."total_amount")' in agg_first.sql


@pytest.mark.parametrize("join_type", [JoinType.INNER, JoinType.LEFT, JoinType.ANTI])
def test_a_slot_on_a_summary_not_behind_a_semi_edge_is_rejected(
    join_type: JoinType,
) -> None:
    graph = extended_shop()
    tree = customer_summary_tree(graph, join_type)
    variant = ValueSlotVariant(tree, (ValueSlot("value1", COUNT_COLUMN),))
    with pytest.raises(SqlBuildError, match="not a COUNT or AGG column"):
        build_value_slot_sql(graph, variant)


@pytest.mark.parametrize(
    "child, column",
    [("orders_by_customer", "customer_id"), ("orders", "total_amount")],
)
def test_a_slot_on_a_key_or_a_plain_table_is_rejected(child: str, column: str) -> None:
    graph = extended_shop()
    tree = customer_summary_tree(graph, JoinType.SEMI, child)
    variant = ValueSlotVariant(tree, (ValueSlot("value1", TableColumn(child, column)),))
    with pytest.raises(SqlBuildError, match="not a COUNT or AGG column"):
        build_value_slot_sql(graph, variant)


def test_build_value_slot_sql_needs_a_variant() -> None:
    with pytest.raises(SqlBuildError, match="not a ValueSlotVariant"):
        build_value_slot_sql(extended_shop(), "customer")


def test_exists_conditions_on_a_table_that_is_not_a_semi_child_raise() -> None:
    graph = extended_shop()
    tree = customer_summary_tree(graph, JoinType.ANTI)
    with pytest.raises(SqlBuildError, match="not the child of a SEMI edge"):
        build_join_sql(graph, tree, exists_conditions={"orders_by_customer": ["1=1"]})


@pytest.mark.parametrize(
    "sql",
    ["SELECT 1", 'SELECT "{value1}" WHERE x {op1} {value1}', "{value1} {op1}"],
)
def test_a_template_whose_markers_do_not_match_its_slots_is_rejected(sql: str) -> None:
    with pytest.raises(SqlBuildError, match="markers do not match"):
        text_template(sql)


def test_a_template_needs_sql_text_and_value_slots() -> None:
    with pytest.raises(SqlBuildError, match="sql must be a string"):
        ValueSlotTemplate(None, ())
    with pytest.raises(SqlBuildError, match="not a ValueSlot"):
        ValueSlotTemplate("{op1} {value1}", ("value1",))
