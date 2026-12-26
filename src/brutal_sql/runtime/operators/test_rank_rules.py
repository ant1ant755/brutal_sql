"""Tests for the top-N-per-group tie-breaks and group checks (ANT-130)."""

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.runtime import read_hints
from brutal_sql.runtime.operators import TopNPerGroupOperator
from brutal_sql.runtime.operators.rank_rules import (
    partition_may_be_null,
    sorts_by_group_column,
    tie_break_keys,
)
from brutal_sql.runtime.operators.select_items import OutputItem, output_items
from brutal_sql.runtime.operators.test_window import (
    FROM,
    JOIN_ORDERS,
    plain,
    shop_graph,
)
from brutal_sql.runtime.operators.top_n_per_group import groups_are_sound

GRAPH = shop_graph()
OPERATOR = TopNPerGroupOperator(GRAPH)
ORDERS = plain(("orders.id", "orders.customer_id", "orders.ordered_at"), FROM["orders"])
COMPLAINTS = plain(
    ("complaints.id", "complaints.order_id", "complaints.created_at"),
    FROM["complaints"],
)
"""complaints.order_id is a nullable key, followed by no JOIN."""
COMPLAINT_ORDERS = plain(
    ("complaints.id", "complaints.order_id", "complaints.created_at")
    + ("orders.id", "orders.ordered_at"),
    FROM["complaints"],
    JOIN_ORDERS.format("complaints"),
)
"""The inner JOIN to orders follows complaints.order_id: never NULL."""
LEFT_COMPLAINT_ORDERS = plain(
    COMPLAINT_ORDERS.output_columns,
    FROM["complaints"],
    "LEFT " + JOIN_ORDERS.format("complaints"),
)
NO_KEY = plain(("orders.customer_id", "orders.ordered_at"), FROM["orders"])


def item(candidate: Candidate, name: str) -> OutputItem:
    """Return the output item of candidate named name."""
    return next(found for found in output_items(GRAPH, candidate) if found.name == name)


def keys_of(candidate: Candidate, *used: str) -> tuple[str, ...]:
    """Return tie_break_keys of candidate, with the used items named."""
    items = output_items(GRAPH, candidate)
    return tie_break_keys(GRAPH, items, tuple(item(candidate, name) for name in used))


def parameters(question: str) -> dict[str, object]:
    """Return the top_n_per_group hint of question, with the question."""
    hint = next(h for h in read_hints(question) if h.operator == "top_n_per_group")
    return {"hint": hint, "question": question}


def test_the_selected_primary_keys_break_ties() -> None:
    assert keys_of(ORDERS, "orders.customer_id", "orders.ordered_at") == (
        '"orders"."id"',
    )
    assert keys_of(
        COMPLAINT_ORDERS, "complaints.order_id", "complaints.created_at"
    ) == ('"complaints"."id"', '"orders"."id"')


def test_without_a_selected_key_every_other_column_breaks_ties() -> None:
    assert keys_of(NO_KEY, "orders.ordered_at") == ('"orders"."customer_id"',)
    assert keys_of(NO_KEY, "orders.customer_id", "orders.ordered_at") == ()


def test_a_nullable_key_no_join_follows_or_a_left_joined_table_may_be_null() -> None:
    complaint_order = item(COMPLAINTS, "complaints.order_id")
    assert partition_may_be_null(GRAPH, COMPLAINTS.sql_template, complaint_order)
    left_order = item(LEFT_COMPLAINT_ORDERS, "orders.id")
    assert partition_may_be_null(GRAPH, LEFT_COMPLAINT_ORDERS.sql_template, left_order)
    left_key = item(LEFT_COMPLAINT_ORDERS, "complaints.order_id")
    assert partition_may_be_null(GRAPH, LEFT_COMPLAINT_ORDERS.sql_template, left_key)


def test_a_not_null_key_or_one_an_inner_join_follows_is_never_null() -> None:
    customer = item(ORDERS, "orders.customer_id")
    assert not partition_may_be_null(GRAPH, ORDERS.sql_template, customer)
    joined = item(COMPLAINT_ORDERS, "complaints.order_id")
    assert not partition_may_be_null(GRAPH, COMPLAINT_ORDERS.sql_template, joined)


def test_a_sort_column_of_the_partitions_table_is_shared_by_the_group() -> None:
    partition = item(COMPLAINT_ORDERS, "complaints.order_id")
    order_date = item(COMPLAINT_ORDERS, "orders.ordered_at")
    own_date = item(COMPLAINT_ORDERS, "complaints.created_at")
    assert sorts_by_group_column(GRAPH, partition, order_date)
    assert not sorts_by_group_column(GRAPH, partition, own_date)
    not_a_key = item(ORDERS, "orders.ordered_at")
    assert not sorts_by_group_column(GRAPH, not_a_key, own_date)


def test_row_number_breaks_ties_by_the_key_and_rank_keeps_them() -> None:
    plain_sql = OPERATOR.apply(ORDERS, parameters("latest 2 orders per customer"))
    assert 'DESC NULLS LAST, "orders"."id" ASC) AS "rn"' in plain_sql.sql_template
    with_ties = OPERATOR.apply(
        ORDERS, parameters("latest 2 orders per customer including ties")
    )
    assert 'DESC NULLS LAST) AS "rn"' in with_ties.sql_template
    assert '"orders"."id" ASC' not in with_ties.sql_template


def test_a_partition_that_may_be_null_or_a_shared_sort_never_applies() -> None:
    question = "last 2 complaints per order"
    assert not OPERATOR.applies_to(COMPLAINTS, parameters(question))
    assert not OPERATOR.applies_to(LEFT_COMPLAINT_ORDERS, parameters(question))


def test_the_inner_joined_complaints_rank_by_their_own_date() -> None:
    question = "last 2 complaints per order"
    ranked = OPERATOR.apply(COMPLAINT_ORDERS, parameters(question)).sql_template
    assert (
        'PARTITION BY "complaints"."order_id" ORDER BY "complaints"."created_at" '
        'DESC NULLS LAST, "complaints"."id" ASC, "orders"."id" ASC)'
    ) in ranked


@pytest.mark.parametrize("question", ["last 2 complaints per order"])
def test_without_their_own_date_inner_joined_complaints_never_rank(
    question: str,
) -> None:
    """Sorted by the order's date, a group of one order's complaints would
    be ranked by a value they all share."""
    no_own_date = plain(
        ("complaints.id", "complaints.order_id", "orders.id", "orders.ordered_at"),
        FROM["complaints"],
        JOIN_ORDERS.format("complaints"),
    )
    assert not OPERATOR.applies_to(no_own_date, parameters(question))


ITEMS_BY_ORDER_DATE = plain(
    ("order_items.id", "order_items.quantity", "orders.id", "orders.customer_id")
    + ("orders.ordered_at",),
    FROM["order_items"],
    JOIN_ORDERS.format("order_items"),
)
"""order items with their order's date: ranked per customer, ties broken by
both selected keys."""


def test_items_per_customer_still_rank_by_their_orders_date() -> None:
    ranked = OPERATOR.apply(
        ITEMS_BY_ORDER_DATE, parameters("latest 2 order items per customer")
    ).sql_template
    assert (
        'ORDER BY "orders"."ordered_at" DESC NULLS LAST, "order_items"."id" ASC, '
        '"orders"."id" ASC)'
    ) in ranked


def test_groups_are_sound_reads_every_group_rule() -> None:
    customer, ordered = item(ORDERS, "orders.customer_id"), item(
        ORDERS, "orders.ordered_at"
    )
    assert groups_are_sound(GRAPH, ORDERS, customer, ordered)
    nullable = item(COMPLAINTS, "complaints.order_id")
    created = item(COMPLAINTS, "complaints.created_at")
    assert not groups_are_sound(GRAPH, COMPLAINTS, nullable, created)
    joined = item(COMPLAINT_ORDERS, "complaints.order_id")
    order_date = item(COMPLAINT_ORDERS, "orders.ordered_at")
    assert not groups_are_sound(GRAPH, COMPLAINT_ORDERS, joined, order_date)
    one_row = item(ORDERS, "orders.id")
    assert not groups_are_sound(GRAPH, ORDERS, one_row, ordered)
