"""Tests for answer_totals (ANT-134): a "total <column>" is answered by its SUM."""

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.graph import TableColumn
from brutal_sql.runtime.answer import AnswerError
from brutal_sql.runtime.answer_totals import (
    AskedTotal,
    asked_totals,
    drops_total,
    holds_one_row,
)
from brutal_sql.runtime.operators.test_ratio import SUM_BY_COUNTRY, shop_graph
from brutal_sql.runtime.pipeline_model import Version
from brutal_sql.scoring.retrieve import Match

GRAPH = shop_graph()
QUANTITY = AskedTotal("total quantity", (TableColumn("order_items", "quantity"),))
AMOUNT = AskedTotal("total of total amount", (TableColumn("orders", "total_amount"),))


def version_of(sql: str) -> Version:
    """Return a version with no steps over a candidate with this SQL."""
    candidate = Candidate(
        candidate_id="shop/v1/r:orders",
        sentence="orders.",
        sql_template=sql,
        slots=(),
        tree_key="shop",
        shape_id="",
        output_columns=("x",),
    )
    return Version(candidate, (Match(candidate, 0.5, 1),), ())


def test_total_and_sum_of_a_column_are_asked() -> None:
    assert asked_totals("the product with the lowest total quantity", GRAPH) == (
        QUANTITY,
    )
    (found,) = asked_totals("the order with the highest sum of the quantity", GRAPH)
    assert found.phrase == "sum of the quantity"
    assert found.columns == QUANTITY.columns


def test_two_totals_come_back_in_question_order() -> None:
    found = asked_totals("total quantity and total total amount per order", GRAPH)
    assert [total.phrase for total in found] == [
        "total quantity",
        "total total amount",
    ]


@pytest.mark.parametrize(
    "question",
    [
        "the order with the lowest total amount",
        "the product with the lowest quantity",
        "the customer who spent the most",
        "the total number of orders",
        "",
    ],
)
def test_no_total_is_asked(question: str) -> None:
    assert asked_totals(question, GRAPH) == ()


def test_a_version_that_sums_the_column_keeps_the_total() -> None:
    summed = version_of(
        'SELECT SUM("order_items"."quantity") AS "agg1"\n'
        'FROM "shop"."order_items" AS "order_items"'
    )
    assert not drops_total(summed, [QUANTITY])
    assert not drops_total(version_of(SUM_BY_COUNTRY.sql_template), [AMOUNT])
    assert not drops_total(version_of('SELECT 1\nFROM "shop"."orders"'), [])


@pytest.mark.parametrize(
    "sql",
    [
        'SELECT "order_items"."quantity"\nFROM "shop"."order_items" AS "order_items"',
        'SELECT MIN("order_items"."quantity") AS "agg1"\nFROM "shop"."order_items"',
        'SELECT SUM("orders"."total_amount") AS "agg1"\nFROM "shop"."orders"',
    ],
)
def test_a_version_that_never_sums_the_column_drops_the_total(sql: str) -> None:
    assert drops_total(version_of(sql), [QUANTITY])


@pytest.mark.parametrize(
    ("version", "totals"),
    [
        ("version", [QUANTITY]),
        (None, [QUANTITY]),
    ],
)
def test_drops_total_needs_a_version(version: object, totals: object) -> None:
    with pytest.raises(AnswerError):
        drops_total(version, totals)  # type: ignore[arg-type]


def test_drops_total_needs_asked_totals() -> None:
    summed = version_of('SELECT 1\nFROM "shop"."orders"')
    with pytest.raises(AnswerError):
        drops_total(summed, ["total quantity"])  # type: ignore[list-item]
    with pytest.raises(AnswerError):
        drops_total(summed, None)  # type: ignore[arg-type]


@pytest.mark.parametrize(("question", "graph"), [(None, GRAPH), ("total", None)])
def test_asked_totals_needs_a_question_and_a_graph(
    question: object, graph: object
) -> None:
    with pytest.raises(AnswerError):
        asked_totals(question, graph)  # type: ignore[arg-type]


ITEM_ROWS = AskedTotal("total quantity", QUANTITY.columns, "order_items")
ITEMS_SQL = (
    'SELECT "order_items"."quantity"\nFROM "shop"."order_items" AS "order_items"'
)


def test_a_version_of_one_row_per_the_phrases_table_keeps_the_total() -> None:
    """Each order item is its own group, so its quantity is its total."""
    assert holds_one_row(version_of(ITEMS_SQL).candidate, ITEM_ROWS)
    assert not drops_total(version_of(ITEMS_SQL), [ITEM_ROWS])


@pytest.mark.parametrize(
    ("sql", "total"),
    [
        (ITEMS_SQL, QUANTITY),
        (
            'SELECT "order_items"."quantity"\nFROM "shop"."orders" AS "orders"\n'
            'LEFT JOIN "shop"."order_items" AS "order_items" '
            'ON "order_items"."order_id" = "orders"."id"',
            ITEM_ROWS,
        ),
    ],
)
def test_other_versions_still_drop_the_total(sql: str, total: AskedTotal) -> None:
    assert not holds_one_row(version_of(sql).candidate, total)
    assert drops_total(version_of(sql), [total])


def test_asked_totals_names_the_table_the_question_asks_about() -> None:
    (found,) = asked_totals("the order item with the lowest total quantity", GRAPH)
    assert found.row_table == "order_items"
    (other,) = asked_totals("the order with the lowest total quantity", GRAPH)
    assert other.row_table is None
