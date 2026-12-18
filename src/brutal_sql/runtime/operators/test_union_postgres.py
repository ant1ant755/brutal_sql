"""The UNION operator on joins_shop (ANT-104).

Never skipped: start the database with `docker compose up -d`. Customers 1
and 3 placed orders, customers 1 and 2 filed complaints.
"""

from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, create_engine

from brutal_sql.candidates import Candidate, build_candidates, fill_candidate
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph
from brutal_sql.runtime import read_hints
from brutal_sql.runtime.operators import UnionOperator, union_pairs

pytestmark = pytest.mark.postgres

S = "joins_shop"
QUESTION = "Customers who placed an order or made a complaint"
HAND_WRITTEN = f"""SELECT c.id FROM {S}.customer c
    JOIN {S}.orders o ON o.customer_id = c.id
    UNION
    SELECT c.id FROM {S}.customer c
    JOIN {S}.complaints m ON m.customer_id = c.id"""
SEMI_ORDERS = "customer+orders[orders_customer_id_fkey:semi:customer]/v0/r:customer"
SEMI_COMPLAINTS = (
    "complaints+customer[complaints_customer_id_fkey:semi:customer]/v0/r:customer"
)
LEFT_COMPLAINTS = (
    "complaints+customer[complaints_customer_id_fkey:left:customer]/v0/r:customer"
)
INNER_ORDERS = "customer+orders[orders_customer_id_fkey:inner:]/v0/r:customer"


@pytest.fixture(scope="module")
def graph(joins_shop_schema: ConnectionSettings) -> Graph:
    return annotated_shop(joins_shop_schema)


@pytest.fixture(scope="module")
def candidates(graph: Graph) -> dict[str, Candidate]:
    built = build_candidates(graph, 3, 1, 0, 0)
    return {candidate.candidate_id: candidate for candidate in built}


@pytest.fixture(scope="module")
def connection(joins_shop_schema: ConnectionSettings) -> Iterator[Connection]:
    engine = create_engine(joins_shop_schema.to_sqlalchemy_url())
    try:
        with engine.connect() as open_connection:
            yield open_connection
    finally:
        engine.dispose()


def parameters(other: Candidate, question: str = QUESTION) -> dict[str, object]:
    """Return the union parameters of the question with the other candidate."""
    hint = next(h for h in read_hints(question) if h.operator == "union")
    return {"other": other, "hint": hint, "question": question}


def rows(connection: Connection, candidate: Candidate) -> list[tuple]:
    """Return the candidate's rows, sorted."""
    filled = fill_candidate(candidate)
    found = connection.exec_driver_sql(filled.sql, filled.parameters).fetchall()
    return sorted(tuple(row) for row in found)


def test_customers_who_placed_an_order_or_made_a_complaint_equal_a_hand_written_union(
    graph: Graph, candidates: dict[str, Candidate], connection: Connection
) -> None:
    first, second = candidates[SEMI_ORDERS], candidates[SEMI_COMPLAINTS]
    union = UnionOperator(graph).apply(first, parameters(second))
    expected = sorted(connection.exec_driver_sql(HAND_WRITTEN).fetchall())
    assert rows(connection, union) == expected == [(1,), (2,), (3,)]
    assert union.sentence == (
        "customer who placed orders or customer who filed complaints."
    )


def test_union_pairs_finds_the_pair_among_the_top_candidates(
    graph: Graph, candidates: dict[str, Candidate]
) -> None:
    ranked = [
        candidates[INNER_ORDERS],
        candidates[SEMI_COMPLAINTS],
        candidates[LEFT_COMPLAINTS],
        candidates[SEMI_ORDERS],
    ]
    hint = next(h for h in read_hints(QUESTION) if h.operator == "union")
    pairs = union_pairs(UnionOperator(graph), ranked, hint, QUESTION)
    assert pairs == ((candidates[SEMI_ORDERS], candidates[SEMI_COMPLAINTS]),)


@pytest.mark.parametrize("refused", [LEFT_COMPLAINTS, INNER_ORDERS])
def test_join_candidates_that_repeat_or_keep_every_root_are_refused(
    graph: Graph, candidates: dict[str, Candidate], refused: str
) -> None:
    operator = UnionOperator(graph)
    semi_orders, other = candidates[SEMI_ORDERS], candidates[refused]
    assert not operator.applies_to(semi_orders, parameters(other))
    assert not operator.applies_to(other, parameters(candidates[SEMI_COMPLAINTS]))
