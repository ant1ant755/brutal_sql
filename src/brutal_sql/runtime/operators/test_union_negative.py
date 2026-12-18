"""Tests for the UNION operator (ANT-104): what it refuses, and why."""

from types import MappingProxyType

import pytest

from brutal_sql.runtime import OperatorRegistry, read_hints
from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators import (
    OrderLimitOperator,
    UnionOperator,
    WhereOperator,
    is_plain_select,
)
from brutal_sql.runtime.operators.test_union import (
    OPERATOR,
    ORDERS_EXISTS,
    QUESTION,
    WITH_COMPLAINTS,
    WITH_ORDERS,
    rooted,
    shop_graph,
    union_parameters,
)
from brutal_sql.runtime.values import extract_values

ORDER_COLUMNS = ("id", "ordered_at")
COMPLAINED_ORDERS = rooted(
    'WHERE EXISTS (SELECT 1 FROM "shop"."complaints" AS "complaints" '
    'WHERE "complaints"."order_id" = "orders"."id")',
    "orders who got complaints, on ordered at.",
    ORDER_COLUMNS,
    root="orders",
)
ORDERS_WITH_ITEMS = rooted(
    'WHERE EXISTS (SELECT 1 FROM "shop"."order_items" AS "order_items" '
    'WHERE "order_items"."order_id" = "orders"."id")',
    "orders who has order items, on ordered at.",
    ORDER_COLUMNS,
    name="i",
    root="orders",
)


def test_the_same_sql_twice_is_not_a_union() -> None:
    copy = rooted(f"WHERE EXISTS {ORDERS_EXISTS}", "copy.", name="copy")
    question = "Customers who placed an order or placed an order"
    assert not OPERATOR.applies_to(WITH_ORDERS, union_parameters(copy, question))


def test_a_part_naming_another_table_is_not_matched() -> None:
    question = "Customers who placed an order or made a complaint about an order"
    assert not OPERATOR.applies_to(
        WITH_ORDERS, union_parameters(WITH_COMPLAINTS, question)
    )


def test_a_candidate_with_a_longer_branch_than_its_part_is_refused() -> None:
    longer = rooted(
        'WHERE EXISTS (SELECT 1 FROM "shop"."orders" AS "orders" JOIN '
        '"shop"."order_items" AS "order_items" ON "order_items"."order_id" = '
        '"orders"."id" WHERE "orders"."customer_id" = "customer"."id")',
        "customer who placed orders that has order items.",
        name="long",
    )
    assert not OPERATOR.applies_to(longer, union_parameters(WITH_COMPLAINTS))
    question = "Customers who placed an order with order items or made a complaint"
    assert OPERATOR.applies_to(longer, union_parameters(WITH_COMPLAINTS, question))


def test_the_root_must_be_named_before_the_or() -> None:
    question = "Who placed an order or made a complaint"
    parameters = union_parameters(WITH_COMPLAINTS, question)
    assert not OPERATOR.applies_to(WITH_ORDERS, parameters)


def test_two_or_words_are_ambiguous_and_refused() -> None:
    question = "Customers who placed an order or made a complaint or a return"
    parameters = union_parameters(WITH_COMPLAINTS, question)
    assert len(parameters["hint"].words) == 2  # type: ignore[attr-defined]
    assert not OPERATOR.applies_to(WITH_ORDERS, parameters)


def test_a_hint_whose_place_is_not_or_is_refused() -> None:
    words = (MatchedWords("or", 0, 2),)
    hint = Hint("union", MappingProxyType({}), words, "test")
    parameters = {"other": WITH_COMPLAINTS, "hint": hint, "question": QUESTION}
    assert not OPERATOR.applies_to(WITH_ORDERS, parameters)


def test_a_question_that_is_not_text_is_refused() -> None:
    parameters = union_parameters(WITH_COMPLAINTS)
    parameters["question"] = None
    assert not OPERATOR.applies_to(WITH_ORDERS, parameters)


def test_an_other_that_is_not_a_candidate_raises() -> None:
    parameters = union_parameters(WITH_COMPLAINTS)
    parameters["other"] = "customer"
    with pytest.raises(OperatorError, match="'other' must be a Candidate"):
        OPERATOR.applies_to(WITH_ORDERS, parameters)


def test_a_hint_of_another_operator_raises() -> None:
    parameters = union_parameters(WITH_COMPLAINTS)
    parameters["hint"] = next(iter(read_hints("top 3 orders")))
    with pytest.raises(OperatorError, match="'hint' must be a 'union' Hint"):
        OPERATOR.applies_to(WITH_ORDERS, parameters)


def test_a_graph_that_is_not_a_graph_raises() -> None:
    with pytest.raises(OperatorError, match="graph must be a Graph"):
        UnionOperator("shop")  # type: ignore[arg-type]


def test_rewrite_raises_when_the_operator_does_not_apply() -> None:
    with pytest.raises(OperatorError, match="does not apply"):
        OPERATOR.rewrite(WITH_COMPLAINTS, union_parameters(WITH_ORDERS))


def test_the_registry_skips_the_union_without_its_parameters() -> None:
    registry = OperatorRegistry()
    registry.register(OPERATOR)
    assert registry.applicable(WITH_ORDERS, {}) == ()
    found = registry.apply_if_applicable(
        "union", WITH_ORDERS, union_parameters(WITH_COMPLAINTS)
    )
    assert found is not None and "\nUNION\n" in found.sql_template


def test_where_and_order_limit_refuse_a_union_candidate() -> None:
    graph, complained = shop_graph(), COMPLAINED_ORDERS
    question = "Orders that got a complaint or have order items"
    union = OPERATOR.apply(complained, union_parameters(ORDERS_WITH_ITEMS, question))
    assert not is_plain_select(union.sql_template)
    after = "orders after 2026-01-01"
    where = {"value": extract_values(after, graph)[0], "question": after}
    assert WhereOperator(graph).applies_to(complained, where)
    assert not WhereOperator(graph).applies_to(union, where)
    latest = "latest 3 orders"
    hint = next(h for h in read_hints(latest) if h.operator == "order_limit")
    order = {"hint": hint, "question": latest}
    assert OrderLimitOperator(graph).applies_to(complained, order)
    assert not OrderLimitOperator(graph).applies_to(union, order)
