"""ANT-118: counted nouns on the joins_shop candidates, trees of up to 3 tables.

Never skipped: start the database with `docker compose up -d`.
"""

import pytest

from brutal_sql.candidates import Candidate, build_candidates, fill_candidate
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.derived_defaults import extend_with_derived_nodes
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph, TableColumn
from brutal_sql.runtime import extract_values
from brutal_sql.runtime.operators import WhereOperator
from brutal_sql.sentences import BLANK
from brutal_sql.sql.test_join_builder_postgres import open_connection

pytestmark = pytest.mark.postgres

COUNT_ORDERS = TableColumn("orders_by_customer", "count_orders")
COUNT_ORDER_ITEMS = TableColumn("order_items_by_order", "count_order_items")
EXAMPLES = (
    "orders with more than 1 order items",
    "orders with more than 1 complaints",
)


@pytest.fixture(scope="module")
def counted_shop(joins_shop_schema: ConnectionSettings) -> Graph:
    return extend_with_derived_nodes(annotated_shop(joins_shop_schema))


@pytest.fixture(scope="module")
def shop_candidates(counted_shop: Graph) -> list[Candidate]:
    return build_candidates(counted_shop, 3, 1, 1, 1, searchable=True)


def open_on(candidates: list[Candidate], column: TableColumn) -> list[Candidate]:
    """Return the open value-slot candidates whose slot is on column."""
    return [
        candidate
        for candidate in candidates
        if BLANK in candidate.sentence
        and [slot.column for slot in candidate.value_slots] == [column]
    ]


def where_applies(graph: Graph, candidate: Candidate, question: str) -> bool:
    """Return True if WHERE applies the question's first value to candidate."""
    parameters = {"value": extract_values(question, graph)[0], "question": question}
    return WhereOperator(graph).applies_to(candidate, parameters)


def test_the_examples_bind_no_orders_count_slot(
    counted_shop: Graph, shop_candidates: list[Candidate]
) -> None:
    slots = open_on(shop_candidates, COUNT_ORDERS)
    assert len(slots) >= 6
    for question in EXAMPLES:
        for candidate in slots:
            assert not where_applies(counted_shop, candidate, question), question


def test_order_items_bind_their_own_count_slot(
    counted_shop: Graph, shop_candidates: list[Candidate]
) -> None:
    greater = [
        candidate
        for candidate in open_on(shop_candidates, COUNT_ORDER_ITEMS)
        if candidate.value_slots[0].operators == (">",)
    ]
    assert greater
    for candidate in greater:
        assert where_applies(counted_shop, candidate, EXAMPLES[0])


def test_more_than_1_orders_still_binds_and_finds_customer_1(
    counted_shop: Graph,
    shop_candidates: list[Candidate],
    joins_shop_schema: ConnectionSettings,
) -> None:
    question = "customers with more than 1 orders"
    greater = "customer with number of orders greater than ___."
    candidate = next(c for c in shop_candidates if c.sentence == greater)
    parameters = {"value": extract_values(question, counted_shop)[0]}
    parameters["question"] = question
    operator = WhereOperator(counted_shop)
    bound, values = operator.apply_with_values(candidate, parameters)
    assert values == {"value1": 1}
    filled = fill_candidate(bound, values=values)
    with open_connection(joins_shop_schema) as connection:
        rows = connection.exec_driver_sql(filled.sql, filled.parameters).fetchall()
    assert [row[0] for row in rows] == [1]


def test_employees_under_manager_2_still_binds(
    counted_shop: Graph, shop_candidates: list[Candidate]
) -> None:
    recursive = [c for c in shop_candidates if c.sql_template.startswith("WITH")]
    question = "employees under manager 2"
    assert any(where_applies(counted_shop, c, question) for c in recursive)


def test_counted_nouns_only_claim_values_they_follow(
    counted_shop: Graph, shop_candidates: list[Candidate]
) -> None:
    amounts = [
        candidate
        for candidate in shop_candidates
        if "orders.total_amount" in candidate.output_columns
        and BLANK not in candidate.sentence
        and len(candidate.tree_key.split("[")[0].split("+")) >= 3
    ]
    assert amounts
    before = "total amount of orders over 100"
    assert any(where_applies(counted_shop, c, before) for c in amounts)
    for candidate in amounts:
        assert not where_applies(counted_shop, candidate, EXAMPLES[1])


NAMED_TOTAL_AMOUNT = (
    "total amount over 100 for orders",
    "orders with total amount over 100 and complaints",
    "total amount of orders more than 100 with complaints",
    "orders with total amount more than 100 and complaints",
)
MAIN_TOTAL_AMOUNT_FILTERS = 151
"""Candidates of the sweep that main filters by total_amount for these."""


def test_a_named_total_amount_keeps_its_filter_after_a_counted_noun(
    counted_shop: Graph, shop_candidates: list[Candidate]
) -> None:
    amounts = [
        candidate
        for candidate in shop_candidates
        if "orders.total_amount" in candidate.output_columns
        and BLANK not in candidate.sentence
    ]
    reference = "orders with total amount over 100"
    expected = [c for c in amounts if where_applies(counted_shop, c, reference)]
    assert len(expected) == MAIN_TOTAL_AMOUNT_FILTERS
    for question in NAMED_TOTAL_AMOUNT:
        filtered = [c for c in amounts if where_applies(counted_shop, c, question)]
        assert filtered == expected, question


def test_slot_nouns_away_from_the_value_bind_no_orders_count_slot(
    counted_shop: Graph, shop_candidates: list[Candidate]
) -> None:
    slots = open_on(shop_candidates, COUNT_ORDERS)
    for question in (
        "orders costing more than 100 that have order items",
        "orders worth more than 100 from customers with complaints",
    ):
        for candidate in slots:
            assert not where_applies(counted_shop, candidate, question), question
