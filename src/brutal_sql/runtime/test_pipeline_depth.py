"""Tests for the deeper per-group matches (ANT-128), on a hand-built shop graph."""

import dataclasses

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.runtime import extract_values, read_hints
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators.test_window import (
    FROM,
    JOIN_CUSTOMER,
    JOIN_ORDERS,
    plain,
    shop_graph,
)
from brutal_sql.runtime.pipeline_depth import (
    DEFAULT_PER_OPERATOR,
    deeper_matches,
    grouping_hints,
)
from brutal_sql.scoring.retrieve import Match

GRAPH = shop_graph()
LATEST_2 = "latest 2 orders per customer"
ORDER_COLUMNS = ("orders.id", "orders.customer_id", "orders.ordered_at")
CUSTOMER_JOIN = (
    'JOIN "shop"."orders" AS "orders" ON "orders"."customer_id" = "customer"."id"'
)


def named(candidate_id: str, candidate: Candidate) -> Candidate:
    """Return the candidate under its own id."""
    return dataclasses.replace(candidate, candidate_id=candidate_id)


ORDERS = named("orders", plain(ORDER_COLUMNS, FROM["orders"]))
CUSTOMER_ORDERS = named(
    "customer_orders",
    plain(("customer.id",) + ORDER_COLUMNS, FROM["customer"], CUSTOMER_JOIN),
)
ITEMS = named(
    "items",
    plain(
        ("order_items.id", "order_items.quantity", "orders.ordered_at", "customer.id"),
        FROM["order_items"],
        JOIN_ORDERS.format("order_items"),
        JOIN_CUSTOMER,
    ),
)
"""A 3-table tree whose rows are order_items' rows."""
LEFT_MANY = named(
    "left_many",
    plain(("customer.id",) + ORDER_COLUMNS, FROM["customer"], "LEFT " + CUSTOMER_JOIN),
)
"""customer LEFT JOIN orders: a customer with no order adds a NULL row."""
FILTERED = named(
    "filtered",
    plain(
        ORDER_COLUMNS,
        FROM["orders"],
        'WHERE EXISTS (SELECT 1 FROM "shop"."order_items" AS "i" '
        'WHERE "i"."order_id" = "orders"."id")',
    ),
)
GROUPED = named(
    "grouped",
    plain(
        ("orders.customer_id", "orders.ordered_at"),
        FROM["orders"],
        'GROUP BY "orders"."customer_id", "orders"."ordered_at"',
    ),
)
CUSTOMER_ORDER_ITEMS = named(
    "customer_order_items",
    plain(
        ("customer.id",) + ORDER_COLUMNS + ("order_items.id",),
        FROM["customer"],
        CUSTOMER_JOIN,
        'JOIN "shop"."order_items" AS "order_items" ON '
        '"order_items"."order_id" = "orders"."id"',
    ),
)
"""customer JOIN orders JOIN order_items: order_items rows, so each order
repeats once per item."""
ORDER_AMOUNTS = named(
    "order_amounts",
    plain(ORDER_COLUMNS + ("orders.total_amount",), FROM["orders"]),
)
COMPLAINTS = named(
    "complaints",
    plain(
        ("complaints.id", "complaints.order_id", "complaints.created_at"),
        FROM["complaints"],
    ),
)
"""complaints.order_id is a nullable key: a complaint with no order."""
CUSTOMERS = named(
    "customers", plain(("customer.id", "customer.country"), FROM["customer"])
)
"""No date: top-N per group never applies to it."""


def ranked(*candidates: Candidate) -> list[Match]:
    """Return the candidates as a full ranking, best first."""
    return [Match(c, 0.9 - rank / 100, rank) for rank, c in enumerate(candidates, 1)]


def deeper(
    question: str, top_count: int, *candidates: Candidate, **options: int
) -> list[Match]:
    """Return the deeper matches of a ranking whose first top_count are top."""
    ranking = ranked(*candidates)
    hints = read_hints(question)
    return deeper_matches(
        question,
        hints,
        ranking[:top_count],
        ranking,
        graph=GRAPH,
        values=extract_values(question, GRAPH, hints),
        **options,
    )


def ids(found: list[Match]) -> list[str]:
    """Return the candidate ids of matches."""
    return [match.candidate.candidate_id for match in found]


@pytest.mark.parametrize(
    ("question", "operator"),
    [
        (LATEST_2, "top_n_per_group"),
        ("earliest order for each customer", "top_n_per_group"),
        ("running total of total amount per customer", "window"),
        ("days between each order and the customer's previous order", "window"),
        ("orders above the customer's average total amount", "compare_group"),
    ],
)
def test_a_hint_that_names_a_group_is_a_grouping_hint(
    question: str, operator: str
) -> None:
    found = grouping_hints(question, read_hints(question))
    assert operator in found
    assert all(hint.parameters["partition"] for hint in found[operator])


@pytest.mark.parametrize(
    "question",
    [
        "latest 2 orders",
        "the customer with the most orders",
        "orders with total amount above average",
        "orders with total amount more than 7",
        "share of total amount by country",
        "customers",
    ],
)
def test_order_limit_overall_compare_and_ungrouped_hints_never_go_deeper(
    question: str,
) -> None:
    assert grouping_hints(question, read_hints(question)) == {}
    everything = (CUSTOMERS, ORDERS, CUSTOMER_ORDERS, ITEMS)
    assert deeper(question, 1, *everything) == []


def test_the_per_group_candidate_below_the_top_k_is_brought_in() -> None:
    found = deeper(
        LATEST_2, 1, CUSTOMERS, LEFT_MANY, FILTERED, GROUPED, CUSTOMER_ORDERS, ORDERS
    )
    assert ids(found) == ["orders"]
    assert found[0].rank == 6, "a deeper match keeps its own rank"


def test_nothing_goes_deeper_when_a_top_match_takes_the_hint() -> None:
    assert deeper(LATEST_2, 2, CUSTOMERS, ORDERS, ORDER_AMOUNTS) == []


def test_at_most_per_operator_deeper_matches_in_ranking_order() -> None:
    copies = [named(f"orders_{n}", ORDERS) for n in range(5)]
    found = deeper(LATEST_2, 1, CUSTOMERS, *copies)
    assert DEFAULT_PER_OPERATOR == 3
    assert ids(found) == ["orders_0", "orders_1", "orders_2"]
    assert ids(deeper(LATEST_2, 1, CUSTOMERS, *copies, per_operator=1)) == ["orders_0"]


def test_the_result_is_the_same_every_time() -> None:
    candidates = (CUSTOMERS, LEFT_MANY, ORDERS, ITEMS, ORDER_AMOUNTS)
    assert deeper(LATEST_2, 1, *candidates) == deeper(LATEST_2, 1, *candidates)


def test_a_joined_filtered_or_grouped_candidate_is_never_brought_in() -> None:
    joined = (CUSTOMER_ORDERS, LEFT_MANY, CUSTOMER_ORDER_ITEMS, ITEMS)
    assert deeper(LATEST_2, 1, CUSTOMERS, *joined, FILTERED, GROUPED) == []


def test_a_window_hint_brings_in_the_single_table_it_ranks() -> None:
    question = "running total of total amount of orders per customer"
    found = deeper(question, 1, CUSTOMERS, CUSTOMER_ORDERS, ORDER_AMOUNTS)
    assert ids(found) == ["order_amounts"]


@pytest.mark.parametrize(
    "question",
    [
        "top 1 order by quantity per customer",
        "top 2 orders by quantity per customer",
        "running total of quantity of order items per customer",
        "running total of total amount per customer",
        "last 2 complaints per order",
        "latest 2 orders per customer country",
        "latest 1 order total amount per customer",
        "latest 2 orders amount per customer",
    ],
)
def test_ranking_another_tables_column_or_a_nullable_group_never_goes_deeper(
    question: str,
) -> None:
    """Quantity is an order_items column; order_items has no key to customer;
    no table is ranked before "per customer"; complaints.order_id is
    nullable; "country" is no orders column; total_amount is a column the
    window over ordered_at never reads."""
    candidates = (CUSTOMERS, ORDERS, ORDER_AMOUNTS, ITEMS, COMPLAINTS)
    assert deeper(question, 1, *candidates) == []


@pytest.mark.parametrize(
    "question",
    [
        "latest order per customer from the UK",
        "latest order per customer named Alice",
        "latest order per customer in Germany",
        "first 2 orders per customer that contain order items",
        "latest 2 orders per customer placed in 2026",
        "latest 2 orders per customer with total amount more than 5",
    ],
)
def test_a_question_with_a_value_or_an_unread_word_never_goes_deeper(
    question: str,
) -> None:
    candidates = (CUSTOMERS, CUSTOMER_ORDERS, CUSTOMER_ORDER_ITEMS)
    assert deeper(question, 1, *candidates) == []


@pytest.mark.parametrize(
    "arguments",
    [
        {"question": None},
        {"hints": ["latest"]},
        {"hints": None},
        {"top": [ORDERS]},
        {"ranking": None},
        {"graph": "shop"},
        {"values": None},
        {"values": ["2026"]},
        {"per_operator": 0},
        {"per_operator": True},
        {"per_operator": 2.0},
    ],
)
def test_wrong_arguments_raise(arguments: dict[str, object]) -> None:
    ranking = ranked(CUSTOMERS, ORDERS)
    call = {
        "question": LATEST_2,
        "hints": read_hints(LATEST_2),
        "top": ranking[:1],
        "ranking": ranking,
        "graph": GRAPH,
        "values": [],
        "per_operator": 3,
    } | arguments
    question, hints, top, ranking = (
        call.pop(name) for name in ("question", "hints", "top", "ranking")
    )
    with pytest.raises(OperatorError):
        deeper_matches(question, hints, top, ranking, **call)
