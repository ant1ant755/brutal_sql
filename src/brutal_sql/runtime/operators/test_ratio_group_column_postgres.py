"""A share groups by the column the question names after "by" (ANT-131).

"share of quantity by order date" must group by orders.ordered_at, not by
the orders key. joins_shop gives each order its own date, so both look
alike there; each test here changes the data inside a transaction that is
always rolled back (two orders on one date, two products with one title,
a NULL date), so grouping by the key gives other rows than the
hand-written query. Never skipped: start the database with
`docker compose up -d`.
"""

from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, create_engine

from brutal_sql.candidates import Candidate, build_candidates, fill_candidate
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.prepared_schema import DEFAULT_CAPS
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph
from brutal_sql.runtime.operators import AggFillOperator, RatioOperator
from brutal_sql.runtime.operators.test_ratio import ratio_parameters
from brutal_sql.runtime.operators.test_ratio_sweep_postgres import normal

pytestmark = pytest.mark.postgres

S = "joins_shop"
ITEMS = f"FROM {S}.order_items i"
ITEMS_ORDERS = f"{ITEMS} JOIN {S}.orders o ON o.id = i.order_id"
QUANTITY_SHARE = "SUM(i.quantity)::numeric / SUM(SUM(i.quantity)) OVER ()"
AMOUNT_SHARE = "SUM(o.total_amount) / SUM(SUM(o.total_amount)) OVER ()"
SAME_DATE = f"UPDATE {S}.orders SET ordered_at = '2026-01-05' WHERE id = 11"
NO_DATE = f"UPDATE {S}.orders SET ordered_at = NULL WHERE id = 11"
SAME_TITLE = f"UPDATE {S}.products SET title = 'Pen' WHERE id = 2"
SAME_NAME = f"UPDATE {S}.customer SET name = 'Alice', country = 'UK' WHERE id = 3"
BY_ORDER_DATE = f"SELECT o.ordered_at, {QUANTITY_SHARE} {ITEMS_ORDERS} GROUP BY 1"
CASES = {
    "share of quantity by order date, two orders on one date": (
        SAME_DATE,
        BY_ORDER_DATE,
        [1.0],
    ),
    "share of quantity by order date, an order with no date": (
        NO_DATE,
        BY_ORDER_DATE,
        [0.375, 0.625],
    ),
    "share of quantity by title, two products with one title": (
        SAME_TITLE,
        f"""SELECT p.title, {QUANTITY_SHARE} {ITEMS}
        JOIN {S}.products p ON p.id = i.product_id GROUP BY 1""",
        [1.0],
    ),
    "share of quantity by order, two orders on one date": (
        SAME_DATE,
        f"SELECT i.order_id, {QUANTITY_SHARE} {ITEMS} GROUP BY 1",
        [0.375, 0.625],
    ),
    "share of total amount by customer name, two customers with one name": (
        SAME_NAME,
        f"""SELECT c.name, {AMOUNT_SHARE} FROM {S}.orders o
        JOIN {S}.customer c ON c.id = o.customer_id GROUP BY 1""",
        [1.0],
    ),
    "share of quantity by customer country, two customers in one country": (
        SAME_NAME,
        f"""SELECT c.country, {QUANTITY_SHARE} {ITEMS_ORDERS}
        JOIN {S}.customer c ON c.id = o.customer_id GROUP BY 1""",
        [1.0],
    ),
}
REFUSED = [
    "share of quantity by date",
    "share of quantity by order month",
    "share of quantity by order size",
    "share of quantity by complaint date",
    "share of quantity by name",
    "share of orders by customer's country",
]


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


@pytest.fixture
def rolled_back(joins_shop_schema: ConnectionSettings) -> Iterator[Connection]:
    """A connection whose changes are always rolled back."""
    engine = create_engine(joins_shop_schema.to_sqlalchemy_url())
    try:
        with engine.connect() as connection:
            transaction = connection.begin()
            try:
                yield connection
            finally:
                transaction.rollback()
    finally:
        engine.dispose()


def applied(graph: Graph, summed: list[Candidate], question: str) -> list:
    """Return the candidates the ratio of question applies to."""
    operator, parameters = RatioOperator(graph), ratio_parameters(question)
    return [c for c in summed if operator.applies_to(c, parameters)]


def ratio_rows(graph: Graph, connection: Connection, candidate, question: str):
    """Return the normalised rows of the ratio of question on candidate."""
    parameters = ratio_parameters(question)
    filled = fill_candidate(RatioOperator(graph).apply(candidate, parameters))
    return normal(connection.exec_driver_sql(filled.sql, filled.parameters).all())


def test_share_by_order_date_groups_by_ordered_at(
    graph: Graph, summed: list[Candidate]
) -> None:
    question = "share of quantity by order date"
    operator, parameters = RatioOperator(graph), ratio_parameters(question)
    found = applied(graph, summed, question)
    assert found, "no candidate took the question"
    for candidate in found:
        ratio = operator.choose(candidate, parameters)
        assert ratio is not None and ratio.form.group.expression == (
            '"orders"."ordered_at"'
        ), candidate.candidate_id


@pytest.mark.parametrize("case", sorted(CASES))
def test_share_matches_the_hand_written_query_when_groups_tie(
    graph: Graph, summed: list[Candidate], rolled_back: Connection, case: str
) -> None:
    question = case.split(",")[0]
    change, hand_written, shares = CASES[case]
    rolled_back.exec_driver_sql(change)
    expected = normal(rolled_back.exec_driver_sql(hand_written).all())
    assert sorted(share for *_, share in expected) == shares
    found = applied(graph, summed, question)
    assert found, f"no candidate took {question!r}"
    for candidate in found:
        rows = ratio_rows(graph, rolled_back, candidate, question)
        assert rows == expected, candidate.candidate_id


def test_a_share_over_three_tables_groups_by_the_named_column(
    graph: Graph, summed: list[Candidate], rolled_back: Connection
) -> None:
    question = "share of quantity by order date"
    rolled_back.exec_driver_sql(SAME_DATE)
    trees = [c for c in applied(graph, summed, question) if c.tree_key.count("+") >= 2]
    assert trees, "no tree of three or more tables took the question"
    for candidate in trees:
        rows = ratio_rows(graph, rolled_back, candidate, question)
        assert [share for _, share in rows] == [1.0], candidate.candidate_id


def test_the_tie_changes_are_rolled_back(
    joins_shop_schema: ConnectionSettings,
) -> None:
    engine = create_engine(joins_shop_schema.to_sqlalchemy_url())
    try:
        with engine.connect() as connection:
            query = f"SELECT COUNT(DISTINCT ordered_at) FROM {S}.orders"
            assert connection.exec_driver_sql(query).scalar() == 3
    finally:
        engine.dispose()


@pytest.mark.parametrize("question", REFUSED)
def test_a_group_the_question_does_not_name_exactly_is_refused(
    graph: Graph, summed: list[Candidate], question: str
) -> None:
    assert applied(graph, summed, question) == [], question
