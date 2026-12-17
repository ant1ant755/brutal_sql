"""Definition of done for ANT-102: the ratio operator on joins_shop.

Never skipped: start the database with `docker compose up -d`. joins_shop
has 3 orders (10, 11, 12); order 10 has a complaint (1000), and complaint
1001 has no order. So 1 of 3 orders got a complaint (33.3%), and 1 of 2
complaints is about an order (50%). Total amounts by country: UK 14.50
(Alice's orders 10 and 11), DE 0.00 (Carol's order 12); Bob (FR) has none.
"""

import dataclasses
from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, create_engine

from brutal_sql.candidates import Candidate, build_candidates, fill_candidate
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.annotated_graph import build_annotated_graph
from brutal_sql.flow.fetch_schema_graph import fetch_schema_graph
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph, draft_annotations
from brutal_sql.runtime.operators import AggFillOperator, RatioOperator
from brutal_sql.runtime.operators.test_order_limit_postgres import find
from brutal_sql.runtime.operators.test_ratio import ratio_parameters

pytestmark = pytest.mark.postgres

LEFT_ORDERS = "complaints+orders[complaints_order_id_fkey:left:orders]"
LEFT_COMPLAINTS = "complaints+orders[complaints_order_id_fkey:left:complaints]"
INNER_COUNTRY = "customer+orders[orders_customer_id_fkey:inner:]"
LEFT_COUNTRY = "customer+orders[orders_customer_id_fkey:left:customer]"
PART = "Percentage of orders that got a complaint"
SHARE = "Share of total amount by country"
HAND_WRITTEN = """SELECT 100.0 * COUNT(DISTINCT complaints.order_id)
             / COUNT(DISTINCT orders.id) AS pct_with_complaint
FROM joins_shop.orders
LEFT JOIN joins_shop.complaints ON complaints.order_id = orders.id"""
EMPTY_SCHEMA = "ant102_ratio_empty"
EMPTY_DDL = [
    f"DROP SCHEMA IF EXISTS {EMPTY_SCHEMA} CASCADE",
    f"CREATE SCHEMA {EMPTY_SCHEMA}",
    f"CREATE TABLE {EMPTY_SCHEMA}.orders (id integer PRIMARY KEY)",
    f"""CREATE TABLE {EMPTY_SCHEMA}.complaints (id integer PRIMARY KEY,
        order_id integer REFERENCES {EMPTY_SCHEMA}.orders (id))""",
]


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


def rows_of(connection: Connection, candidate: Candidate) -> list[tuple]:
    """Fill the candidate (no values) and return its rows."""
    filled = fill_candidate(candidate)
    return connection.exec_driver_sql(filled.sql, filled.parameters).fetchall()


def applied_everywhere(
    graph: Graph, candidates: list[Candidate], question: str
) -> list[Candidate]:
    """Return the ratio of every candidate it applies to, after AGG fill SUM."""
    operator, agg_fill = RatioOperator(graph), AggFillOperator(graph)
    parameters = ratio_parameters(question)
    found = []
    for candidate in candidates:
        if agg_fill.has_versions(candidate, {"question": question}):
            sums = {s: "SUM" for s in candidate.slots if s.startswith("agg")}
            candidate = agg_fill.apply(candidate, {"functions": sums})
        if operator.applies_to(candidate, parameters):
            found.append(operator.apply(candidate, parameters))
    return found


def test_percentage_of_orders_with_a_complaint_matches_hand_written_query(
    graph: Graph, candidates: list[Candidate], connection: Connection
) -> None:
    base = find(candidates, LEFT_ORDERS, ("count_orders",))
    ratio = RatioOperator(graph).apply(base, ratio_parameters(PART))
    rows = rows_of(connection, ratio)
    expected = connection.exec_driver_sql(HAND_WRITTEN).fetchall()
    assert rows == expected
    assert float(rows[0][0]) == pytest.approx(100 / 3)
    assert ratio.sentence.endswith(", percentage of orders with complaints.")


def test_only_the_orders_rooted_left_join_answers_the_percentage(
    graph: Graph, candidates: list[Candidate]
) -> None:
    operator, parameters = RatioOperator(graph), ratio_parameters(PART)
    applied = [c.candidate_id for c in candidates if operator.applies_to(c, parameters)]
    assert applied == [find(candidates, LEFT_ORDERS, ("count_orders",)).candidate_id]


def test_percentage_of_complaints_with_an_order_counts_complaints(
    graph: Graph, candidates: list[Candidate], connection: Connection
) -> None:
    question = "percentage of complaints with an order"
    operator = RatioOperator(graph)
    left_orders = find(candidates, LEFT_ORDERS, ("count_orders",))
    assert not operator.applies_to(left_orders, ratio_parameters(question))
    base = find(candidates, LEFT_COMPLAINTS, ("count_complaints",))
    rows = rows_of(connection, operator.apply(base, ratio_parameters(question)))
    assert float(rows[0][0]) == pytest.approx(50.0)


def share_by_country(
    graph: Graph, candidates: list[Candidate], question: str
) -> Candidate:
    """Return SUM(total_amount) by country (inner join), with the ratio applied."""
    base = find(candidates, INNER_COUNTRY, ("customer.country", "agg1"))
    summed = AggFillOperator(graph).apply(base, {"question": question})
    return RatioOperator(graph).apply(summed, ratio_parameters(question))


def test_share_of_total_amount_by_country_sums_to_one(
    graph: Graph, candidates: list[Candidate], connection: Connection
) -> None:
    ratio = share_by_country(graph, candidates, SHARE)
    shares = dict(rows_of(connection, ratio))
    assert set(shares) == {"UK", "DE"}
    assert float(sum(shares.values())) == pytest.approx(1.0)
    assert float(shares["UK"]) == pytest.approx(1.0) and shares["DE"] == 0
    assert ratio.sentence.endswith(
        "total of total amount, by country, share of total amount by country."
    )


def test_percentage_of_total_amount_by_country_sums_to_100(
    graph: Graph, candidates: list[Candidate], connection: Connection
) -> None:
    question = "Percentage of total amount by country"
    ratio = share_by_country(graph, candidates, question)
    percentages = dict(rows_of(connection, ratio))
    assert float(sum(percentages.values())) == pytest.approx(100.0)
    assert ratio.output_columns == ("customer.country", "percentage")


def test_share_of_orders_by_country_counts_every_order_once(
    graph: Graph, candidates: list[Candidate], connection: Connection
) -> None:
    question, columns = "share of orders by country", (
        "customer.country",
        "count_orders",
    )
    operator, parameters = RatioOperator(graph), ratio_parameters(question)
    left = find(candidates, LEFT_COUNTRY, columns)
    assert not operator.applies_to(left, parameters), "orders on the nullable side"
    ratio = operator.apply(find(candidates, INNER_COUNTRY, columns), parameters)
    shares = dict(rows_of(connection, ratio))
    assert float(shares["UK"]) == pytest.approx(2 / 3)
    assert float(shares["DE"]) == pytest.approx(1 / 3)
    assert float(sum(shares.values())) == pytest.approx(1.0)


def test_zero_total_amount_gives_null_shares_not_an_error(
    graph: Graph, candidates: list[Candidate], connection: Connection
) -> None:
    connection.exec_driver_sql("UPDATE joins_shop.orders SET total_amount = 0")
    ratio = share_by_country(graph, candidates, SHARE)
    shares = dict(rows_of(connection, ratio))
    assert set(shares) == {"UK", "DE"}
    assert all(share is None for share in shares.values())


@pytest.mark.parametrize(
    "question", [PART, SHARE, "share of orders by country", "% of orders by customer"]
)
def test_every_ratio_the_operator_makes_runs(
    graph: Graph, candidates: list[Candidate], connection: Connection, question: str
) -> None:
    ratios = applied_everywhere(graph, candidates, question)
    assert ratios, f"no candidate took the ratio of {question!r}"
    for ratio in ratios:
        assert rows_of(connection, ratio) is not None, ratio.candidate_id


@pytest.fixture(scope="module")
def empty_orders(postgres_settings: ConnectionSettings) -> Iterator[Graph]:
    """Create empty orders and complaints tables, then drop them (local container)."""
    settings = dataclasses.replace(postgres_settings, schema_name=EMPTY_SCHEMA)
    engine = create_engine(settings.to_sqlalchemy_url())
    try:
        with engine.begin() as setup:
            for statement in EMPTY_DDL:
                setup.exec_driver_sql(statement)
        annotations = draft_annotations(fetch_schema_graph(settings))
        for entry in annotations["tables"].values():
            entry["type"] = "entity"
        for entry in annotations["edges"].values():
            entry.update(verb_forward="is about", verb_backward="received")
        yield build_annotated_graph(settings, annotations)
    finally:
        with engine.begin() as teardown:
            teardown.exec_driver_sql(EMPTY_DDL[0])
        engine.dispose()


def test_no_orders_gives_a_null_percentage_not_an_error(
    empty_orders: Graph, joins_shop_schema: ConnectionSettings
) -> None:
    candidates = build_candidates(empty_orders, 2, 1, 1, 1)
    base = find(candidates, LEFT_ORDERS, ("count_orders",))
    ratio = RatioOperator(empty_orders).apply(base, ratio_parameters(PART))
    assert f'"{EMPTY_SCHEMA}"."orders"' in ratio.sql_template
    engine = create_engine(joins_shop_schema.to_sqlalchemy_url())
    try:
        with engine.connect() as connection:
            assert rows_of(connection, ratio) == [(None,)]
    finally:
        engine.dispose()
