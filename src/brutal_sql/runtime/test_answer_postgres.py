"""Definition of done for ANT-106 on joins_shop, with the real model.

answer_question runs retrieval, the operator pipeline and re-scoring end to
end; the chosen SQL is run read only and compared with hand-written SQL.
Never skipped: start the database with `docker compose up -d`. Extra rows
are added inside a transaction that is rolled back, so the shared
joins_shop rows stay as they are.
"""

from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, create_engine

from brutal_sql.candidates import Candidate, build_candidates
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.read_only_query import run_read_only
from brutal_sql.flow.answer_question import ANSWERED, Answer, answer_question
from brutal_sql.flow.test_answer_question_postgres import SMALL_CAPS
from brutal_sql.flow.test_golden_count_postgres import (
    ANNOTATIONS_FILE,
    annotated_shop,
)
from brutal_sql.graph import Graph
from brutal_sql.runtime import extract_values, read_hints
from brutal_sql.runtime.answer import choose_version, score_versions
from brutal_sql.runtime.pipeline import expand_candidates
from brutal_sql.runtime.pipeline_model import Version
from brutal_sql.scoring import MiniLMEncoder
from brutal_sql.scoring.retrieve import Match

pytestmark = pytest.mark.postgres

S = "joins_shop"
LATEST_2 = "latest 2 orders per customer"
CUSTOMER_ORDERS = "customer+orders[orders_customer_id_fkey:inner:]"
ITEM_TREE = (
    "order_items+orders+products[order_items_order_id_fkey:inner:,"
    "order_items_product_id_fkey:inner:]"
)
EXTRA_ORDER = f"INSERT INTO {S}.orders VALUES (14, 1, '2026-04-01', 3.00)"
"""Alice's newest order: her latest 2 become 14 and 11, so 10 is cut."""
ITEMS_BY_HAND = f"""SELECT i.id FROM {S}.order_items AS i
    JOIN {S}.orders AS o ON o.id = i.order_id
    JOIN {S}.products AS p ON p.id = i.product_id
    WHERE i.quantity > 1 ORDER BY i.id"""
ORDER_ID = 1
"""Where orders.id is in the chosen version's rows (customer.id comes first)."""
LATEST_2_BY_HAND = f"""SELECT id FROM (
    SELECT o.id, ROW_NUMBER() OVER (
        PARTITION BY o.customer_id ORDER BY o.ordered_at DESC, o.id) AS rn
    FROM {S}.orders AS o JOIN {S}.customer AS c ON c.id = o.customer_id) AS t
WHERE rn <= 2 ORDER BY id"""


@pytest.fixture(scope="module")
def encoder() -> MiniLMEncoder:
    return MiniLMEncoder()


@pytest.fixture(scope="module")
def graph(joins_shop_schema: ConnectionSettings) -> Graph:
    return annotated_shop(joins_shop_schema)


@pytest.fixture(scope="module")
def candidates(graph: Graph) -> list[Candidate]:
    return build_candidates(graph, 3, 2, 1, 1)


@pytest.fixture(scope="module")
def latest_2(
    joins_shop_schema: ConnectionSettings,
    tmp_path_factory: pytest.TempPathFactory,
    encoder: MiniLMEncoder,
) -> Answer:
    return answer_question(
        joins_shop_schema,
        S,
        LATEST_2,
        annotations_file=ANNOTATIONS_FILE,
        work_folder=tmp_path_factory.mktemp("ant106"),
        caps=SMALL_CAPS,
        encoder=encoder,
    )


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


def order_ids(connection: Connection, answer: Answer) -> list[int]:
    """Run the chosen SQL; return the orders.id column, sorted."""
    assert answer.chosen is not None
    query = answer.chosen.query
    result = connection.exec_driver_sql(query.sql, query.parameters)
    assert list(result.keys())[:2] == ["id", "id"], "customer.id, then orders.id"
    return sorted(row[ORDER_ID] for row in result)


def test_latest_2_orders_per_customer_picks_top_n_per_group_with_its_trail(
    latest_2: Answer,
) -> None:
    assert latest_2.status == ANSWERED
    chosen = latest_2.chosen
    assert chosen is not None
    assert chosen.version.operators == ("top_n_per_group",)
    (step,) = chosen.trail.steps
    assert step.words == ("latest 2", "per customer")
    words = " ".join(chosen.trail.trigger_words)
    assert all(word in words for word in ("latest", "2", "per customer"))
    assert chosen.trail.final.sentence.endswith("latest 2 per customer.")
    assert chosen.trail.final.score == chosen.score == latest_2.final_score
    assert latest_2.versions[0].version == chosen.version


def test_latest_2_binds_its_n_and_matches_hand_written_sql(
    latest_2: Answer, connection: Connection
) -> None:
    assert latest_2.chosen is not None
    query = latest_2.chosen.query
    assert list(query.parameters.values()) == [2]
    assert "%(value1)s" in query.sql
    connection.exec_driver_sql(EXTRA_ORDER)
    expected = [row[0] for row in connection.exec_driver_sql(LATEST_2_BY_HAND)]
    assert expected == [11, 12, 14]
    assert order_ids(connection, latest_2) == expected


def test_latest_2_runs_through_the_read_only_runner(
    latest_2: Answer, joins_shop_schema: ConnectionSettings
) -> None:
    assert latest_2.chosen is not None
    query = latest_2.chosen.query
    rows = run_read_only(joins_shop_schema, query.sql, query.parameters)
    assert rows.columns[:2] == ("id", "id"), "customer.id, then orders.id"
    assert sorted(row[ORDER_ID] for row in rows.rows) == [10, 11, 12]


def test_versions_are_scored_best_first(latest_2: Answer) -> None:
    scores = [scored.score for scored in latest_2.versions]
    assert scores == sorted(scores, reverse=True)
    assert len(latest_2.versions) >= 3, "plain, top-N and ORDER BY versions"


def one(candidates: list[Candidate], tree: str, sentence: str) -> Candidate:
    (found,) = [c for c in candidates if c.tree_key == tree and c.sentence == sentence]
    return found


def versions_of(graph: Graph, question: str, candidate: Candidate) -> list[Version]:
    hints = read_hints(question)
    values = extract_values(question, graph, hints)
    match = Match(candidate, 0.5, 1)
    return expand_candidates(question, [match], hints, values, graph=graph)


UNASKED = [
    (
        "customers and the orders they placed, with order dates",
        "customer placed orders, on ordered at.",
        LATEST_2,
    ),
    (
        "show each customer with their orders and when they were ordered",
        "customer placed orders, on ordered at.",
        "the latest order",
    ),
    (
        "orders placed by customers with their total amount",
        "orders placed by customer, with total amount.",
        "orders placed by customer with total amount more than 5",
    ),
]
"""(plain question, plain candidate, question that asks for operators)."""


@pytest.mark.parametrize("plain_question, sentence, operator_question", UNASKED)
def test_unasked_operator_scores_below_the_plain_version(
    graph: Graph,
    candidates: list[Candidate],
    encoder: MiniLMEncoder,
    plain_question: str,
    sentence: str,
    operator_question: str,
) -> None:
    candidate = one(candidates, CUSTOMER_ORDERS, sentence)
    built = versions_of(graph, operator_question, candidate)
    unasked = [version for version in built if version.operator_count]
    assert unasked, "the operator question gives no operator version"
    plain = Version(candidate, (Match(candidate, 0.5, 1),))
    scored = score_versions(plain_question, [*unasked, plain], encoder=encoder)
    assert scored[0].version == plain, [s.version.operators for s in scored]
    chosen = choose_version(scored)
    assert chosen is not None and chosen.trail.steps == ()


def test_three_table_tree_chooses_the_asked_filter_and_matches_sql(
    graph: Graph,
    candidates: list[Candidate],
    encoder: MiniLMEncoder,
    joins_shop_schema: ConnectionSettings,
) -> None:
    question = (
        "order items with their orders and products where quantity is more than 1"
    )
    items = [c for c in candidates if c.tree_key == ITEM_TREE and not c.is_aggregation]
    hints = read_hints(question)
    values = extract_values(question, graph, hints)
    found = [Match(c, 0.5, rank) for rank, c in enumerate(items, start=1)]
    versions = expand_candidates(question, found, hints, values, graph=graph)
    chosen = choose_version(score_versions(question, versions, encoder=encoder))
    assert chosen is not None
    assert chosen.version.operators == ("where",)
    assert chosen.trail.trigger_words == ("more than", "1")
    assert chosen.query.parameters == {"value1": 1}
    rows = run_read_only(joins_shop_schema, chosen.query.sql, chosen.query.parameters)
    by_hand = run_read_only(joins_shop_schema, ITEMS_BY_HAND)
    assert sorted(row[0] for row in rows.rows) == [row[0] for row in by_hand.rows]
    assert [row[0] for row in by_hand.rows] == [100, 102]
