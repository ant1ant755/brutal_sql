"""The ratio on joins_shop's 3-table trees (ANT-102, review of PR #103).

Never skipped: start the database with `docker compose up -d`. 1 of the 3
orders got a complaint (33.3%); 2 of the 3 customers made one (66.7%).
Wherever the operator applies, it must give that answer: a part joined to
another table, or an inner join that drops a whole row (order 12 has no
items, Bob has no orders), must be refused.
"""

from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, create_engine

from brutal_sql.candidates import Candidate, build_candidates, fill_candidate
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph
from brutal_sql.runtime.operators import RatioOperator
from brutal_sql.runtime.operators.test_ratio import ratio_parameters

pytestmark = pytest.mark.postgres

WRONG_TREES = (
    "complaints+customer+orders[complaints_customer_id_fkey:left:customer,"
    "orders_customer_id_fkey:inner:]",
    "complaints+order_items+orders[complaints_order_id_fkey:left:orders,"
    "order_items_order_id_fkey:inner:]",
)
RIGHT_THREE_TABLES = (
    "complaints+customer+orders[complaints_order_id_fkey:left:orders,"
    "orders_customer_id_fkey:inner:]"
)


@pytest.fixture(scope="module")
def graph(joins_shop_schema: ConnectionSettings) -> Graph:
    return annotated_shop(joins_shop_schema)


@pytest.fixture(scope="module")
def candidates(graph: Graph) -> list[Candidate]:
    return build_candidates(graph, 3, 2, 1, 1)


@pytest.fixture
def connection(joins_shop_schema: ConnectionSettings) -> Iterator[Connection]:
    engine = create_engine(joins_shop_schema.to_sqlalchemy_url())
    try:
        with engine.connect() as open_connection:
            yield open_connection
    finally:
        engine.dispose()


def percentages(
    graph: Graph, candidates: list[Candidate], question: str, connection: Connection
) -> dict[str, float]:
    """Return each applied candidate's tree key and its percentage."""
    operator, parameters = RatioOperator(graph), ratio_parameters(question)
    found = {}
    for candidate in candidates:
        if operator.applies_to(candidate, parameters):
            filled = fill_candidate(operator.apply(candidate, parameters))
            row = connection.exec_driver_sql(filled.sql, filled.parameters).one()
            found[candidate.candidate_id] = float(row[0])
    return found


def test_percentage_of_orders_with_a_complaint_is_right_on_every_tree(
    graph: Graph, candidates: list[Candidate], connection: Connection
) -> None:
    question = "percentage of orders with a complaint"
    found = percentages(graph, candidates, question, connection)
    assert found and all(v == pytest.approx(100 / 3) for v in found.values()), found
    assert any(RIGHT_THREE_TABLES in key for key in found)
    assert not any(tree in key for key in found for tree in WRONG_TREES)


def test_percentage_of_customers_with_a_complaint_is_right_on_every_tree(
    graph: Graph, candidates: list[Candidate], connection: Connection
) -> None:
    question = "percentage of customers with a complaint"
    found = percentages(graph, candidates, question, connection)
    assert found and all(v == pytest.approx(200 / 3) for v in found.values()), found
