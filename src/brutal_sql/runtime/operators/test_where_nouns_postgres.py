"""ANT-123 on the joins_shop candidates (trees of up to 3 tables, derived nodes).

Each item-1 phrasing must bind exactly what "customers with more than 1
orders" binds, and the over / under words must keep the total_amount
filters of ANT-118 and give the hand-written rows. Never skipped: start the
database with `docker compose up -d`. The sweep takes about 10 s.
"""

import pytest

from brutal_sql.candidates import Candidate, fill_candidate
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.graph import Graph, TableColumn
from brutal_sql.runtime.operators.test_where_counted_nouns_postgres import (
    COUNT_ORDER_ITEMS,
    COUNT_ORDERS,
    MAIN_TOTAL_AMOUNT_FILTERS,
    counted_shop,
    open_on,
    shop_candidates,
    where_applies,
)
from brutal_sql.runtime.operators.test_where_nouns import ITEM_ONE
from brutal_sql.runtime.operators.where import WhereOperator
from brutal_sql.runtime.values import extract_values
from brutal_sql.sentences import BLANK
from brutal_sql.sql.test_join_builder_postgres import open_connection

pytestmark = pytest.mark.postgres
__all__ = ["counted_shop", "shop_candidates"]
"""Module fixtures reused from the ANT-118 sweep."""

REFERENCE = "customers with more than 1 orders"
ITEMS_BY_PRODUCT = TableColumn("order_items_by_product", "count_order_items")
BARE_TOTAL_AMOUNT = (
    "total amount above 100 for orders",
    "orders with total amount above 100 and complaints",
    "orders with total amount under 100",
    "orders with total amount below 100 and complaints",
)


def applied(graph: Graph, candidates: list[Candidate], question: str) -> list[str]:
    """Return the ids of the candidates WHERE applies the question's value to."""
    return [
        candidate.candidate_id
        for candidate in candidates
        if where_applies(graph, candidate, question)
    ]


def test_item_1_phrasings_bind_what_the_reference_binds(
    counted_shop: Graph, shop_candidates: list[Candidate]
) -> None:
    expected = applied(counted_shop, shop_candidates, REFERENCE)
    slots = {c.candidate_id for c in open_on(shop_candidates, COUNT_ORDERS)}
    assert len(slots & set(expected)) >= 6
    for question in ITEM_ONE:
        assert applied(counted_shop, shop_candidates, question) == expected, question


def test_a_tie_binds_only_the_slot_of_the_named_group(
    counted_shop: Graph, shop_candidates: list[Candidate]
) -> None:
    by_order = open_on(shop_candidates, COUNT_ORDER_ITEMS)
    by_product = open_on(shop_candidates, ITEMS_BY_PRODUCT)
    assert by_order and by_product
    orders = "orders with more than 1 order items"
    products = "products with more than 1 order items"
    tied = "with more than 1 order items"
    for candidate in by_product:
        assert not where_applies(counted_shop, candidate, orders)
        assert not where_applies(counted_shop, candidate, tied)
    for candidate in by_order:
        assert not where_applies(counted_shop, candidate, products)
        assert not where_applies(counted_shop, candidate, tied)
    assert any(where_applies(counted_shop, c, products) for c in by_product)


def test_bare_comparison_words_keep_the_total_amount_filters(
    counted_shop: Graph, shop_candidates: list[Candidate]
) -> None:
    amounts = [
        candidate
        for candidate in shop_candidates
        if "orders.total_amount" in candidate.output_columns
        and BLANK not in candidate.sentence
    ]
    expected = applied(counted_shop, amounts, "orders with total amount over 100")
    assert len(expected) == MAIN_TOTAL_AMOUNT_FILTERS
    for question in BARE_TOTAL_AMOUNT:
        assert applied(counted_shop, amounts, question) == expected, question


@pytest.mark.parametrize(
    ("question", "condition"),
    [
        ("orders with total amount over 7", "> 7"),
        ("orders with total amount above 7", "> 7"),
        ("orders with total amount under 7", "< 7"),
        ("orders with total amount below 7", "< 7"),
    ],
)
def test_bare_words_give_the_hand_written_rows(
    counted_shop: Graph,
    shop_candidates: list[Candidate],
    joins_shop_schema: ConnectionSettings,
    question: str,
    condition: str,
) -> None:
    orders = next(
        c
        for c in shop_candidates
        if c.tree_key == "orders[]" and "orders.total_amount" in c.output_columns
    )
    parameters = {"value": extract_values(question, counted_shop)[0]}
    parameters["question"] = question
    built, values = WhereOperator(counted_shop).apply_with_values(orders, parameters)
    assert values == {"value1": 7}
    filled = fill_candidate(built, values=values)
    with open_connection(joins_shop_schema) as connection:
        rows = connection.exec_driver_sql(filled.sql, filled.parameters).fetchall()
        by_hand = connection.exec_driver_sql(
            f"SELECT id FROM joins_shop.orders WHERE total_amount {condition}"
        ).fetchall()
    id_index = orders.output_columns.index("orders.id")
    assert sorted(row[id_index] for row in rows) == sorted(row[0] for row in by_hand)
    assert len(by_hand) == 1, "one of orders 10 (7.00), 11 (7.50), 12 (0.00)"
