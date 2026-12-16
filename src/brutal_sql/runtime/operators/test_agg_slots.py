"""Tests for reading AGG slots and rewording their sentence (ANT-97)."""

from brutal_sql.candidates import Candidate
from brutal_sql.graph import TableColumn
from brutal_sql.runtime.operators import agg_slot_columns, rename_aggregates
from brutal_sql.runtime.operators.test_agg_fill import (
    AMOUNT_BY_COUNTRY,
    ORDERS_FROM,
    having_candidate,
    items_candidate,
    shop_graph,
)

DERIVED = Candidate(
    candidate_id="customer+summary[]/v0/r:customer",
    sentence="customer with aggregate of total amount of orders.",
    sql_template='SELECT "customer"."id", "summary"."agg1"\n'
    'FROM "shop"."customer" AS "customer"\n'
    'LEFT JOIN (SELECT "orders"."customer_id", {agg1}(COALESCE("orders"."total_'
    'amount", 0)) AS "agg1" FROM "shop"."orders" AS "orders" GROUP BY '
    '"orders"."customer_id") AS "summary" ON "summary"."customer_id" = '
    '"customer"."id"',
    slots=("agg1",),
    tree_key="customer+summary[]",
    shape_id="",
    output_columns=("customer.id", "summary.agg1"),
)


def test_reads_the_column_of_each_slot_in_slot_order() -> None:
    slots = agg_slot_columns(shop_graph(), items_candidate("price", "quantity"))
    assert [slot.slot_id for slot in slots] == ["agg1", "agg2"]
    assert slots[1].column == TableColumn("order_items", "quantity")
    assert slots[0].output_column == "agg1"


def test_reads_words_from_the_readable_name() -> None:
    (slot,) = agg_slot_columns(shop_graph(), AMOUNT_BY_COUNTRY)
    assert slot.words == "total amount"
    assert slot.names == ("total amount", "total amount")


def test_reads_a_zero_filled_slot_inside_a_derived_subquery() -> None:
    (slot,) = agg_slot_columns(shop_graph(), DERIVED)
    assert slot.column == TableColumn("orders", "total_amount")
    assert slot.output_column == "summary.agg1"


def test_a_slot_repeated_by_having_is_listed_once() -> None:
    candidate = having_candidate()
    assert candidate.sql_template.count("{agg1}") == 2
    slots = agg_slot_columns(shop_graph(), candidate)
    assert [slot.slot_id for slot in slots] == ["agg1"]


def test_a_slot_with_no_column_is_left_out() -> None:
    candidate = Candidate(
        candidate_id="orders[]/g9/r:orders",
        sentence="orders, aggregate of rows.",
        sql_template=f'SELECT {{agg1}}(1) AS "agg1"\n{ORDERS_FROM}',
        slots=("agg1",),
        tree_key="orders[]",
        shape_id="orders[]/g9",
        output_columns=("agg1",),
    )
    assert agg_slot_columns(shop_graph(), candidate) == ()


def test_rename_rewrites_each_slot_by_its_words() -> None:
    slots = agg_slot_columns(shop_graph(), items_candidate("price", "quantity"))
    sentence = "order items, aggregate of price, aggregate of quantity."
    renamed = rename_aggregates(sentence, slots, {"agg1": "MIN", "agg2": "MAX"})
    assert renamed == "order items, lowest price, highest quantity."


def test_rename_rewrites_a_derived_phrase() -> None:
    slots = agg_slot_columns(shop_graph(), DERIVED)
    renamed = rename_aggregates(DERIVED.sentence, slots, {"agg1": "SUM"})
    assert renamed == "customer with total of total amount of orders."


def test_rename_keeps_same_words_with_different_functions() -> None:
    (slot,) = agg_slot_columns(shop_graph(), AMOUNT_BY_COUNTRY)
    twin = slot.__class__("agg2", slot.column, slot.words, slot.names, None)
    sentence = "x, aggregate of total amount, aggregate of total amount."
    functions = {"agg1": "SUM", "agg2": "AVG"}
    assert rename_aggregates(sentence, (slot, twin), functions) == sentence


def test_rename_leaves_a_sentence_without_the_phrase() -> None:
    slots = agg_slot_columns(shop_graph(), AMOUNT_BY_COUNTRY)
    assert rename_aggregates("orders.", slots, {"agg1": "SUM"}) == "orders."


def test_rename_does_not_touch_a_longer_word() -> None:
    slots = agg_slot_columns(shop_graph(), items_candidate("price"))
    sentence = "items, aggregate of prices."
    assert rename_aggregates(sentence, slots, {"agg1": "SUM"}) == sentence
