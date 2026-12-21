"""ANT-106 review: status, plain questions, a 3-table top-N, the guard.

Real MiniLM on joins_shop. Never skipped: start the database with
`docker compose up -d`. Extra rows are added inside a transaction that is
rolled back, so the shared joins_shop rows stay as they are.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Connection, create_engine

from brutal_sql.candidates import Candidate, build_candidates
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.statement_guard import require_read_only_statement
from brutal_sql.flow.answer_question import (
    ANSWERED,
    CANNOT_ANSWER,
    Answer,
    answer_question,
)
from brutal_sql.flow.test_answer_question_postgres import SMALL_CAPS
from brutal_sql.flow.test_golden_count_postgres import (
    ANNOTATIONS_FILE,
    annotated_shop,
)
from brutal_sql.graph import Graph
from brutal_sql.runtime import extract_values, read_hints
from brutal_sql.runtime.answer import choose_version, final_query, score_versions
from brutal_sql.runtime.pipeline import expand_candidates
from brutal_sql.scoring import MiniLMEncoder
from brutal_sql.scoring.retrieve import Match

pytestmark = pytest.mark.postgres

S = "joins_shop"
ITEM_TREE = (
    "order_items+orders+products[order_items_order_id_fkey:inner:,"
    "order_items_product_id_fkey:inner:]"
)
NEWEST_PEN_ITEM = f"INSERT INTO {S}.order_items VALUES (103, 12, 1, 1)"
"""A Pen item on order 12 (the newest order): Pen's latest 2 become 103 and
102, so 100 is cut."""
LATEST_2_PER_PRODUCT_BY_HAND = f"""SELECT id FROM (
    SELECT i.id, ROW_NUMBER() OVER (
        PARTITION BY i.product_id ORDER BY o.ordered_at DESC) AS rn
    FROM {S}.order_items AS i
    JOIN {S}.orders AS o ON o.id = i.order_id
    JOIN {S}.products AS p ON p.id = i.product_id) AS t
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
def work_folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("ant106_status")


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


def ask(
    settings: ConnectionSettings, folder: Path, encoder: MiniLMEncoder, question: str
) -> Answer:
    return answer_question(
        settings,
        S,
        question,
        annotations_file=ANNOTATIONS_FILE,
        work_folder=folder,
        caps=SMALL_CAPS,
        encoder=encoder,
    )


def test_an_asked_operator_that_did_not_apply_is_never_answered(
    joins_shop_schema: ConnectionSettings, work_folder: Path, encoder: MiniLMEncoder
) -> None:
    """The best version is the plain customer/orders rows: "more than 1"
    did not apply, so that SQL would answer another question."""
    question = "customers who placed more than 1 order"
    result = ask(joins_shop_schema, work_folder, encoder, question)
    assert result.status == CANNOT_ANSWER
    assert result.chosen is None and result.final_score is None
    best = result.versions[0].version
    assert "where" in best.not_applicable
    assert best.operators == ()


def test_a_plain_question_end_to_end_chooses_no_operator(
    joins_shop_schema: ConnectionSettings, work_folder: Path, encoder: MiniLMEncoder
) -> None:
    question = "customers and the orders they placed"
    result = ask(joins_shop_schema, work_folder, encoder, question)
    assert result.status == ANSWERED
    assert result.chosen is not None
    assert result.chosen.version.operators == ()
    assert result.chosen.trail.steps == () and result.chosen.query.parameters == {}


def test_three_table_tree_latest_2_per_product_matches_hand_written_sql(
    graph: Graph,
    candidates: list[Candidate],
    encoder: MiniLMEncoder,
    connection: Connection,
) -> None:
    question = "latest 2 order items per product"
    items = [c for c in candidates if c.tree_key == ITEM_TREE and not c.is_aggregation]
    hints = read_hints(question)
    values = extract_values(question, graph, hints)
    found = [Match(c, 0.5, rank) for rank, c in enumerate(items, start=1)]
    versions = expand_candidates(question, found, hints, values, graph=graph)
    chosen = choose_version(score_versions(question, versions, encoder=encoder))
    assert chosen is not None
    assert chosen.version.operators == ("top_n_per_group",)
    assert chosen.trail.trigger_words == ("latest 2", "per product")
    assert chosen.query.parameters == {"value1": 2}
    connection.exec_driver_sql(NEWEST_PEN_ITEM)
    rows = connection.exec_driver_sql(chosen.query.sql, chosen.query.parameters)
    by_hand = [
        row[0] for row in connection.exec_driver_sql(LATEST_2_PER_PRODUCT_BY_HAND)
    ]
    assert by_hand == [101, 102, 103]
    assert sorted(row[0] for row in rows) == by_hand


def test_every_generated_candidate_passes_the_statement_guard(
    candidates: list[Candidate],
) -> None:
    """The guard must never refuse SQL the generator writes."""
    for candidate in candidates:
        require_read_only_statement(candidate.sql_template)


@pytest.mark.parametrize(
    "question",
    [
        "latest 2 orders per customer with total amount more than 5",
        "running total of total amount per customer",
        "percentage of orders with a complaint",
        "customers who placed an order or made a complaint",
    ],
)
def test_every_pipeline_version_passes_the_statement_guard(
    graph: Graph, candidates: list[Candidate], question: str
) -> None:
    hints = read_hints(question)
    values = extract_values(question, graph, hints)
    found = [Match(c, 0.5, rank) for rank, c in enumerate(candidates[:300], 1)]
    for version in expand_candidates(question, found, hints, values, graph=graph):
        require_read_only_statement(final_query(version).sql)


@pytest.mark.parametrize(
    "question",
    ["latest 2 orders per employee", "latest 1 complaint per employee"],
)
def test_a_dropped_per_group_is_never_an_overall_top_n(
    joins_shop_schema: ConnectionSettings,
    work_folder: Path,
    encoder: MiniLMEncoder,
    question: str,
) -> None:
    """orders and complaints have no employee: top-N per group cannot apply;
    order_limit alone would give the newest rows overall, so not answered."""
    result = ask(joins_shop_schema, work_folder, encoder, question)
    assert result.status == CANNOT_ANSWER
    assert result.chosen is None


@pytest.mark.parametrize(
    "question, direction",
    [("latest 5 orders", "DESC"), ("earliest 3 orders", "ASC")],
)
def test_latest_and_earliest_n_orders_are_answered_by_order_limit(
    joins_shop_schema: ConnectionSettings,
    work_folder: Path,
    encoder: MiniLMEncoder,
    question: str,
    direction: str,
) -> None:
    """top_n_per_group cannot apply (no "per ..."), but order_limit used the
    same words, so the phrase is covered and the answer stands."""
    result = ask(joins_shop_schema, work_folder, encoder, question)
    assert result.status == ANSWERED
    assert result.chosen is not None
    assert result.chosen.version.operators == ("order_limit",)
    assert f"{direction} NULLS LAST" in result.chosen.query.sql
