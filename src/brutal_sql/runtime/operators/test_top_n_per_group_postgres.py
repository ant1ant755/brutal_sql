"""Definition of done for ANT-99: top N per group on joins_shop.

Never skipped: start the database with `docker compose up -d`. Extra orders
are added inside a transaction that is rolled back, so the shared joins_shop
rows stay as they are. Customer 1 has orders 10 and 11; order 14 below is an
older third one, so "latest 2 per customer" must drop it.
"""

from collections import Counter
from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, create_engine

from brutal_sql.candidates import Candidate, build_candidates, fill_candidate
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph
from brutal_sql.runtime.operators import TopNPerGroupOperator
from brutal_sql.runtime.operators.test_order_limit_postgres import find
from brutal_sql.runtime.operators.test_top_n_per_group import group_parameters

pytestmark = pytest.mark.postgres

ORDER_COLUMNS = ("orders.id", "orders.customer_id", "orders.ordered_at")
OLDER_ORDER = "INSERT INTO joins_shop.orders VALUES (14, 1, '2025-12-01', 3.00)"
TIED_ORDER = "INSERT INTO joins_shop.orders VALUES (15, 1, '2026-02-10', 2.00)"
CUSTOMER_ORDERS = "customer+orders[orders_customer_id_fkey:inner:]"
PRODUCT_ITEMS = "order_items+products[order_items_product_id_fkey:inner:]"
CUSTOMER_COLUMNS = {"orders.customer_id", "customer.id", "complaints.customer_id"}
HAND_WRITTEN = """SELECT id, customer_id FROM (
    SELECT o.id, o.customer_id, ROW_NUMBER() OVER (
        PARTITION BY o.customer_id ORDER BY o.ordered_at DESC NULLS LAST) AS rn
    FROM joins_shop.orders AS o) AS t
WHERE rn <= 2"""


@pytest.fixture(scope="module")
def graph(joins_shop_schema: ConnectionSettings) -> Graph:
    return annotated_shop(joins_shop_schema)


@pytest.fixture(scope="module")
def candidates(graph: Graph) -> list[Candidate]:
    return build_candidates(graph, 2, 1, 1, 1)


@pytest.fixture
def connection(joins_shop_schema: ConnectionSettings) -> Iterator[Connection]:
    """A connection whose changes are always rolled back."""
    engine = create_engine(joins_shop_schema.to_sqlalchemy_url())
    try:
        with engine.connect() as open_connection:
            transaction = open_connection.begin()
            try:
                yield open_connection
            finally:
                transaction.rollback()
    finally:
        engine.dispose()


def run_ranked(
    graph: Graph, candidate: Candidate, question: str, connection: Connection
) -> list[tuple]:
    """Apply the operator for question, fill its bound N, and return the rows."""
    operator = TopNPerGroupOperator(graph)
    ranked, values = operator.apply_with_values(candidate, group_parameters(question))
    filled = fill_candidate(ranked, values=values)
    return connection.exec_driver_sql(filled.sql, filled.parameters).fetchall()


def test_latest_2_orders_per_customer_matches_hand_written_query(
    graph: Graph, candidates: list[Candidate], connection: Connection
) -> None:
    connection.exec_driver_sql(OLDER_ORDER)
    orders = find(candidates, "orders[]", ORDER_COLUMNS)
    rows = run_ranked(graph, orders, "latest 2 orders per customer", connection)
    expected = connection.exec_driver_sql(HAND_WRITTEN).fetchall()
    assert sorted((row[0], row[1]) for row in rows) == sorted(expected)
    assert sorted(row[0] for row in rows) == [10, 11, 12]
    assert max(Counter(row[1] for row in rows).values()) <= 2
    assert all(row[-1] <= 2 for row in rows)


def test_latest_1_order_per_customer_keeps_the_newest(
    graph: Graph, candidates: list[Candidate], connection: Connection
) -> None:
    orders = find(candidates, "orders[]", ORDER_COLUMNS)
    rows = run_ranked(graph, orders, "latest 1 order per customer", connection)
    assert sorted(row[0] for row in rows) == [11, 12]


def test_including_ties_keeps_orders_tied_on_the_last_place(
    graph: Graph, candidates: list[Candidate], connection: Connection
) -> None:
    connection.exec_driver_sql(TIED_ORDER)
    orders = find(candidates, "orders[]", ORDER_COLUMNS)
    question = "latest 1 order per customer including ties"
    rows = run_ranked(graph, orders, question, connection)
    assert sorted(row[0] for row in rows) == [11, 12, 15]


def test_n_is_bound_and_not_in_the_sql(
    graph: Graph, candidates: list[Candidate], connection: Connection
) -> None:
    orders = find(candidates, "orders[]", ORDER_COLUMNS)
    operator = TopNPerGroupOperator(graph)
    parameters = group_parameters("latest 7 orders per customer")
    ranked, values = operator.apply_with_values(orders, parameters)
    filled = fill_candidate(ranked, values=values)
    assert filled.parameters == {"value1": 7}
    assert "7" not in filled.sql
    assert len(connection.exec_driver_sql(filled.sql, filled.parameters).all()) == 3


def test_partition_must_be_an_output_column_on_joins_shop(
    graph: Graph, candidates: list[Candidate]
) -> None:
    operator = TopNPerGroupOperator(graph)
    parameters = group_parameters("latest 2 orders per customer")
    plain = [c for c in candidates if not c.is_aggregation]
    applied = [c for c in plain if operator.applies_to(c, parameters)]
    assert applied
    for candidate in applied:
        chosen = operator.choose(candidate, parameters).partition.item.name
        assert chosen in candidate.output_columns
    without = [c for c in plain if not set(c.output_columns) & CUSTOMER_COLUMNS]
    assert without
    assert not any(operator.applies_to(c, parameters) for c in without)


def test_every_ranked_candidate_runs_on_joins_shop(
    graph: Graph, candidates: list[Candidate], connection: Connection
) -> None:
    operator = TopNPerGroupOperator(graph)
    parameters = group_parameters("latest 2 orders per customer")
    applied = [c for c in candidates if operator.applies_to(c, parameters)]
    assert len(applied) > 1
    for candidate in applied:
        ranked, values = operator.apply_with_values(candidate, parameters)
        functions = {slot: "SUM" for slot in ranked.slots if slot.startswith("agg")}
        filled = fill_candidate(ranked, functions, values)
        rows = connection.exec_driver_sql(filled.sql, filled.parameters).fetchall()
        assert all(row[-1] <= 2 for row in rows)


def test_aggregation_grouped_by_the_partition_alone_does_not_apply(
    graph: Graph, candidates: list[Candidate]
) -> None:
    operator = TopNPerGroupOperator(graph)
    for question in (
        "top 1 customer by total amount per country",
        "top 3 products by quantity per category",
    ):
        parameters = group_parameters(question)
        aggregations = [c for c in candidates if c.is_aggregation]
        assert not any(operator.applies_to(c, parameters) for c in aggregations)


def test_top_product_by_quantity_per_category_on_a_wider_group_by(
    graph: Graph, connection: Connection
) -> None:
    columns = ("products.category", "products.id", "agg1")
    wider = find(build_candidates(graph, 2, 1, 2, 1), PRODUCT_ITEMS, columns)
    operator = TopNPerGroupOperator(graph)
    parameters = group_parameters("top 1 product by quantity per category")
    ranked, values = operator.apply_with_values(wider, parameters)
    filled = fill_candidate(ranked, {"agg1": "SUM"}, values)
    rows = connection.exec_driver_sql(filled.sql, filled.parameters).fetchall()
    assert rows == [("office", 1, 7, 1)]


@pytest.mark.parametrize(
    ("columns", "question"),
    [
        (
            ("customer.country", "customer.id", "count_orders"),
            "top 1 country by number of orders per customer",
        ),
        (("orders.id", "orders.ordered_at", "agg1"), "latest 1 per order"),
    ],
)
def test_group_by_a_key_and_its_own_columns_does_not_apply(
    graph: Graph, columns: tuple[str, ...], question: str
) -> None:
    tree_key = CUSTOMER_ORDERS if columns[0].startswith("customer") else "orders[]"
    candidate = find(build_candidates(graph, 2, 1, 2, 1), tree_key, columns)
    operator = TopNPerGroupOperator(graph)
    assert not operator.applies_to(candidate, group_parameters(question))


def test_customer_join_orders_ranks_per_customer_but_not_per_order(
    graph: Graph, candidates: list[Candidate], connection: Connection
) -> None:
    columns = ("customer.id", "orders.id", "orders.customer_id", "orders.ordered_at")
    joined = find(candidates, CUSTOMER_ORDERS, columns)
    operator = TopNPerGroupOperator(graph)
    per_order = group_parameters("latest 1 customer per order")
    assert not operator.applies_to(joined, per_order)
    rows = run_ranked(graph, joined, "latest 1 order per customer", connection)
    assert sorted(row[1] for row in rows) == [11, 12]
