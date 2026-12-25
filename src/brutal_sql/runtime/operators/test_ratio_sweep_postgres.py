"""Every ratio on joins_shop at the default caps is right (ANT-102, review 2).

Never skipped: start the database with `docker compose up -d`. All
candidates of the default caps (5 tables, 2 attributes, 2 GROUP BY columns,
2 aggregates) are built; every {aggN} slot is filled with SUM; wherever the
ratio applies, its rows must equal a hand-written query. A candidate that
is refused is fine; a wrong answer is not. Each question must apply to at
least one candidate.
"""

from collections.abc import Iterator
from decimal import Decimal

import pytest
from sqlalchemy import Connection, create_engine

from brutal_sql.candidates import Candidate, build_candidates, fill_candidate
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.prepared_schema import DEFAULT_CAPS
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph
from brutal_sql.runtime.operators import AggFillOperator, RatioOperator
from brutal_sql.runtime.operators.test_ratio import ratio_parameters

pytestmark = pytest.mark.postgres

S = "joins_shop"
BY_COUNTRY = f"FROM {S}.orders o JOIN {S}.customer c ON c.id = o.customer_id"
HAND_WRITTEN = {
    "share of orders by country": f"""SELECT c.country,
        COUNT(*)::numeric / SUM(COUNT(*)) OVER () {BY_COUNTRY} GROUP BY 1""",
    "share of total amount by country": f"""SELECT c.country,
        SUM(o.total_amount) / SUM(SUM(o.total_amount)) OVER () {BY_COUNTRY}
        GROUP BY 1""",
    "share of quantity by country": f"""SELECT c.country,
        SUM(i.quantity)::numeric / SUM(SUM(i.quantity)) OVER ()
        FROM {S}.order_items i JOIN {S}.orders o ON o.id = i.order_id
        JOIN {S}.customer c ON c.id = o.customer_id GROUP BY 1""",
    "percentage of orders with a complaint": f"""SELECT 100.0
        * (SELECT COUNT(DISTINCT order_id) FROM {S}.complaints)
        / (SELECT COUNT(*) FROM {S}.orders)""",
    "percentage of customers with a complaint": f"""SELECT 100.0
        * (SELECT COUNT(DISTINCT customer_id) FROM {S}.complaints)
        / (SELECT COUNT(*) FROM {S}.customer)""",
    "percentage of complaints with an order": f"""SELECT 100.0
        * (SELECT COUNT(*) FROM {S}.complaints WHERE order_id IS NOT NULL)
        / (SELECT COUNT(*) FROM {S}.complaints)""",
    "percentage of customers with an order": f"""SELECT 100.0
        * (SELECT COUNT(DISTINCT customer_id) FROM {S}.orders)
        / (SELECT COUNT(*) FROM {S}.customer)""",
}


@pytest.fixture(scope="module")
def graph(joins_shop_schema: ConnectionSettings) -> Graph:
    return annotated_shop(joins_shop_schema)


@pytest.fixture(scope="module")
def summed(graph: Graph) -> list[Candidate]:
    """Every default-caps candidate, with each {aggN} filled with SUM."""
    agg_fill, found = AggFillOperator(graph), []
    for candidate in build_candidates(graph, *DEFAULT_CAPS[:4]):
        slots = [slot for slot in candidate.slots if slot.startswith("agg")]
        if slots and agg_fill.has_versions(candidate, {}):
            functions = {slot: "SUM" for slot in slots}
            candidate = agg_fill.apply(candidate, {"functions": functions})
        found.append(candidate)
    return found


@pytest.fixture(scope="module")
def connection(joins_shop_schema: ConnectionSettings) -> Iterator[Connection]:
    engine = create_engine(joins_shop_schema.to_sqlalchemy_url())
    try:
        with engine.connect() as open_connection:
            yield open_connection
    finally:
        engine.dispose()


def normal(rows: list) -> list[tuple]:
    """Return rows sorted, with numbers rounded to 4 places."""
    return sorted(
        (
            tuple(
                round(float(v), 4) if isinstance(v, (Decimal, float)) else v
                for v in row
            )
            for row in rows
        ),
        key=str,
    )


@pytest.mark.parametrize("question", sorted(HAND_WRITTEN))
def test_every_ratio_at_the_default_caps_equals_the_hand_written_query(
    graph: Graph, summed: list[Candidate], connection: Connection, question: str
) -> None:
    expected = normal(connection.exec_driver_sql(HAND_WRITTEN[question]).fetchall())
    operator, parameters = RatioOperator(graph), ratio_parameters(question)
    applied = [c for c in summed if operator.applies_to(c, parameters)]
    assert applied, f"no candidate took {question!r}"
    for candidate in applied:
        filled = fill_candidate(operator.apply(candidate, parameters))
        rows = connection.exec_driver_sql(filled.sql, filled.parameters).fetchall()
        assert normal(rows) == expected, candidate.candidate_id


# ANT-119: SUM shares whose answer really splits across two or more non-zero
# groups, so a candidate that duplicates or drops measure rows gets caught.
ITEMS_BY_PRODUCT = f"FROM {S}.order_items i JOIN {S}.products p ON p.id = i.product_id"
SPLIT_SUM_SHARES = {
    "share of quantity by title": f"""SELECT p.title,
        SUM(i.quantity)::numeric / SUM(SUM(i.quantity)) OVER ()
        {ITEMS_BY_PRODUCT} GROUP BY 1""",
    "share of quantity by order": f"""SELECT i.order_id,
        SUM(i.quantity)::numeric / SUM(SUM(i.quantity)) OVER ()
        FROM {S}.order_items i GROUP BY 1""",
}


@pytest.mark.parametrize(
    "question, shares",
    [
        ("share of quantity by title", [("Notebook", 0.125), ("Pen", 0.875)]),
        ("share of quantity by order", [(10, 0.375), (11, 0.625)]),
    ],
)
def test_split_sum_share_hand_written_query_has_two_non_zero_groups(
    connection: Connection, question: str, shares: list[tuple]
) -> None:
    query = SPLIT_SUM_SHARES[question]
    assert normal(connection.exec_driver_sql(query).fetchall()) == shares


@pytest.mark.parametrize("question", sorted(SPLIT_SUM_SHARES))
def test_every_split_sum_share_at_the_default_caps_equals_the_hand_written_query(
    graph: Graph, summed: list[Candidate], connection: Connection, question: str
) -> None:
    expected = normal(connection.exec_driver_sql(SPLIT_SUM_SHARES[question]).fetchall())
    assert len(expected) >= 2 and all(share for _, share in expected), expected
    operator, parameters = RatioOperator(graph), ratio_parameters(question)
    applied = [c for c in summed if operator.applies_to(c, parameters)]
    assert applied, f"no candidate took {question!r}"
    for candidate in applied:
        filled = fill_candidate(operator.apply(candidate, parameters))
        rows = connection.exec_driver_sql(filled.sql, filled.parameters).fetchall()
        assert normal(rows) == expected, candidate.candidate_id
