"""Tests for choosing the partition column of a top-N per group (ANT-99)."""

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.runtime.operators import choose_partition
from brutal_sql.runtime.operators.partition_columns import (
    is_one_row_per_group,
    singular,
)
from brutal_sql.runtime.operators.test_where import (
    COUNT_BY_CUSTOMER,
    orders_candidate,
    shop_graph,
)

GRAPH = shop_graph()
ORDERS = orders_candidate("id", "customer_id", "status", "ordered_at")
CUSTOMER_ORDERS = Candidate(
    candidate_id="customer+orders[]/v3/r:customer",
    sentence="customer placed orders.",
    sql_template='SELECT "customer"."id", "orders"."id", "orders"."ordered_at"\n'
    'FROM "shop"."customer" AS "customer"\n'
    'JOIN "shop"."orders" AS "orders" ON "orders"."customer_id" = "customer"."id"',
    slots=(),
    tree_key="customer+orders[]",
    shape_id="",
    output_columns=("customer.id", "orders.id", "orders.ordered_at"),
)


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("customers", "customer"),
        ("categories", "category"),
        ("Store", "store"),
        ("status", "status"),
        ("address", "address"),
        ("s", "s"),
    ],
)
def test_singular_drops_a_trailing_plural(word: str, expected: str) -> None:
    assert singular(word) == expected


@pytest.mark.parametrize("word", ["customer", "customers", "Customer"])
def test_per_customer_partitions_by_the_foreign_key(word: str) -> None:
    partition = choose_partition(GRAPH, ORDERS, word)
    assert partition.item.name == "orders.customer_id"
    assert partition.words == "customer"


def test_a_column_named_by_the_word_wins() -> None:
    partition = choose_partition(GRAPH, ORDERS, "status")
    assert partition.item.name == "orders.status"
    assert partition.words == "status"


def test_a_table_name_picks_its_primary_key() -> None:
    partition = choose_partition(GRAPH, CUSTOMER_ORDERS, "customers")
    assert partition.item.name == "customer.id"
    assert partition.words == "customer"
    assert partition.item.expression == '"customer"."id"'


def test_aggregation_candidate_partitions_by_its_group_column() -> None:
    partition = choose_partition(GRAPH, COUNT_BY_CUSTOMER, "customer")
    assert partition.item.name == "orders.customer_id"


@pytest.mark.parametrize("word", ["region", "product", "orders count", "id x"])
def test_no_partition_when_no_output_column_matches(word: str) -> None:
    assert choose_partition(GRAPH, ORDERS, word) is None


def test_no_partition_when_the_column_is_not_in_the_output() -> None:
    without_customer = orders_candidate("id", "ordered_at")
    assert choose_partition(GRAPH, without_customer, "customer") is None


def test_an_aggregate_is_never_the_partition() -> None:
    assert choose_partition(GRAPH, COUNT_BY_CUSTOMER, "orders") is None


@pytest.mark.parametrize("word", ["", "   ", None, 3, ("customer",)])
def test_no_partition_for_a_blank_or_non_string_word(word: object) -> None:
    assert choose_partition(GRAPH, ORDERS, word) is None


def test_one_row_per_group_for_an_aggregation_grouped_by_the_partition() -> None:
    partition = choose_partition(GRAPH, COUNT_BY_CUSTOMER, "customer")
    assert is_one_row_per_group(GRAPH, COUNT_BY_CUSTOMER, partition.item)


def test_one_row_per_group_for_the_key_of_a_lone_table() -> None:
    partition = choose_partition(GRAPH, ORDERS, "orders")
    assert partition.item.name == "orders.id"
    assert is_one_row_per_group(GRAPH, ORDERS, partition.item)


def test_several_rows_per_group_for_a_foreign_key_or_a_joined_key() -> None:
    by_customer = choose_partition(GRAPH, ORDERS, "customer")
    assert not is_one_row_per_group(GRAPH, ORDERS, by_customer.item)
    joined = choose_partition(GRAPH, CUSTOMER_ORDERS, "customer")
    assert not is_one_row_per_group(GRAPH, CUSTOMER_ORDERS, joined.item)
