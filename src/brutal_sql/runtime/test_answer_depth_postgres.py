"""ANT-128 end to end on joins_shop at the Ask page's default caps (3/1/1/1).

The per-group candidate of "latest 2 orders per customer" ranks below the
top-k; it is now brought in (pipeline_depth) and the answer matches
hand-written SQL. Never skipped: start the database with
`docker compose up -d`.
"""

from pathlib import Path

import pytest

from brutal_sql.candidates import Caps, build_candidates
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.answer_depth import deeper_matches_of
from brutal_sql.flow.answer_question import ANSWERED, CANNOT_ANSWER, Answer
from brutal_sql.flow.answer_question import answer_with_operators as answer
from brutal_sql.flow.prepared_schema import PreparedSchema, prepare_schema
from brutal_sql.flow.size_estimate import MAX_CANDIDATES
from brutal_sql.flow.test_golden_count_postgres import ANNOTATIONS_FILE
from brutal_sql.runtime import extract_values, read_hints
from brutal_sql.runtime.depth_guards import single_table
from brutal_sql.runtime.pipeline import expand_candidates
from brutal_sql.runtime.pipeline_depth import DEFAULT_PER_OPERATOR, grouping_hints
from brutal_sql.scoring import DEFAULT_TOP_K, MiniLMEncoder, retrieve
from brutal_sql.scoring.retrieve import Match
from brutal_sql.sql.test_join_builder_postgres import open_connection
from brutal_sql.ui.ask_page import CAP_INPUTS

pytestmark = pytest.mark.postgres

S = "joins_shop"
DEFAULT_CAPS = Caps(3, 1, 1, 1, MAX_CANDIDATES)
LATEST_2 = "latest 2 orders per customer"
PER_CUSTOMER = f"""SELECT id FROM (SELECT o.id, ROW_NUMBER() OVER (
    PARTITION BY o.customer_id ORDER BY o.ordered_at {{direction}}) AS rn
    FROM {S}.orders AS o) AS t WHERE rn <= {{n}}"""
OVERALL_LATEST_2 = f"SELECT id FROM {S}.orders ORDER BY ordered_at DESC LIMIT 2"


@pytest.fixture(scope="module")
def prepared(
    joins_shop_schema: ConnectionSettings, tmp_path_factory: pytest.TempPathFactory
) -> PreparedSchema:
    folder: Path = tmp_path_factory.mktemp("ant128")
    return prepare_schema(
        joins_shop_schema,
        S,
        annotations_file=ANNOTATIONS_FILE,
        work_folder=folder,
        caps=DEFAULT_CAPS,
        encoder=MiniLMEncoder(),
    )


def by_hand(settings: ConnectionSettings, sql: str) -> list[int]:
    """Return the first column of a hand-written query, sorted."""
    with open_connection(settings) as connection:
        return sorted(row[0] for row in connection.exec_driver_sql(sql).fetchall())


def order_ids(settings: ConnectionSettings, result: Answer) -> list[int]:
    """Run the chosen SQL; return its orders.id column, sorted."""
    assert result.chosen is not None
    index = result.chosen.version.candidate.output_columns.index("orders.id")
    query = result.chosen.query
    with open_connection(settings) as connection:
        rows = connection.exec_driver_sql(query.sql, query.parameters).fetchall()
    return sorted(row[index] for row in rows)


def top_and_ranking(
    prepared: PreparedSchema, question: str
) -> tuple[list[Match], list[Match]]:
    """Return the retrieved top-k and the full ranking of question."""
    ranking = retrieve(
        question,
        prepared.index,
        prepared.candidates,
        len(prepared.candidates),
        encoder=prepared.encoder,
    )
    return ranking[:DEFAULT_TOP_K], ranking


def test_the_default_caps_are_the_ask_pages() -> None:
    assert tuple(default for *_, default in CAP_INPUTS) == DEFAULT_CAPS[:4]


def test_latest_2_orders_per_customer_matches_hand_written_sql(
    prepared: PreparedSchema, joins_shop_schema: ConnectionSettings
) -> None:
    result = answer(prepared, LATEST_2)
    assert result.status == ANSWERED
    expected = by_hand(joins_shop_schema, PER_CUSTOMER.format(direction="DESC", n=2))
    assert expected == [10, 11, 12]
    assert order_ids(joins_shop_schema, result) == expected
    assert expected != by_hand(joins_shop_schema, OVERALL_LATEST_2)
    step = result.chosen.version.steps[-1]
    assert step.operator == "top_n_per_group"
    assert step.matched_text == ("latest 2", "per customer")
    assert result.chosen.version.base.rank > DEFAULT_TOP_K, "it came from below"


@pytest.mark.parametrize(
    ("question", "direction"),
    [
        ("latest order per customer", "DESC"),
        ("most recent order per customer", "DESC"),
        ("first order per customer", "ASC"),
    ],
)
def test_one_order_per_customer_matches_hand_written_sql(
    prepared: PreparedSchema,
    joins_shop_schema: ConnectionSettings,
    question: str,
    direction: str,
) -> None:
    result = answer(prepared, question)
    expected = by_hand(joins_shop_schema, PER_CUSTOMER.format(direction=direction, n=1))
    assert result.status == ANSWERED, question
    assert order_ids(joins_shop_schema, result) == expected, question


def test_the_deeper_matches_are_few_and_read_orders_alone(
    prepared: PreparedSchema,
) -> None:
    top, _ = top_and_ranking(prepared, LATEST_2)
    hints = read_hints(LATEST_2)
    found = deeper_matches_of(prepared, LATEST_2, top, hints, [])
    assert 1 <= len(found) <= DEFAULT_PER_OPERATOR
    assert all(match.rank > DEFAULT_TOP_K for match in found)
    for match in found:
        assert single_table(match.candidate.sql_template) == "orders"
    assert found == deeper_matches_of(prepared, LATEST_2, top, hints, [])


@pytest.mark.parametrize(
    "question",
    ["latest 2 orders", "orders with total amount under 7", "empty orders"],
)
def test_a_question_without_a_group_gets_no_deeper_match(
    prepared: PreparedSchema, question: str
) -> None:
    top, _ = top_and_ranking(prepared, question)
    hints = read_hints(question)
    assert grouping_hints(question, hints) == {}
    assert deeper_matches_of(prepared, question, top, hints, []) == []


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("first 2 orders per customer that contain order items", [10, 11]),
        ("latest order per customer from the UK", [11]),
        ("latest order per customer named Alice", [11]),
        ("latest order per customer in Germany", [12]),
        ("top 1 order by quantity per customer", [11, 12]),
        ("top 2 orders by quantity per customer", [10, 11, 12]),
    ],
)
def test_a_filter_the_deeper_path_cannot_read_is_never_answered_wrong(
    prepared: PreparedSchema,
    joins_shop_schema: ConnectionSettings,
    question: str,
    expected: list[int],
) -> None:
    """The PR #115 reviews' questions: refused, or the hand-written rows.
    "top N orders by quantity per customer" ranks orders by their items'
    total quantity (Carol's order 12 has none, so it counts as 0).

    "orders that have order items with total amount below the customer's
    average" is wrong on main (AVG of quantity); it gets no deeper match
    (below), so it stays as on main: a follow-up, not this ticket."""
    result = answer(prepared, question)
    if result.status == CANNOT_ANSWER:
        assert result.chosen is None, question
        return
    assert order_ids(joins_shop_schema, result) == expected, question


@pytest.mark.parametrize(
    "question",
    [
        "latest order per customer from the UK",
        "first 2 orders per customer that contain order items",
        "latest 2 orders per customer placed in 2026",
        "orders that have order items with total amount below the customer's average",
        "top 1 order by quantity per customer",
        "top 2 orders by quantity per customer",
        "last 2 complaints per order",
    ],
)
def test_a_question_the_deeper_path_cannot_fully_read_gets_no_deeper_match(
    prepared: PreparedSchema, question: str
) -> None:
    top, _ = top_and_ranking(prepared, question)
    hints = read_hints(question)
    values = extract_values(question, prepared.graph, hints)
    assert grouping_hints(question, hints), "it has a per-group hint"
    assert deeper_matches_of(prepared, question, top, hints, values) == []


@pytest.mark.parametrize(
    ("question", "n"),
    [
        ("latest 1 order total amount per customer", 1),
        ("latest 2 orders amount per customer", 2),
        ("latest 2 orders total per customer", 2),
        ("latest 2 orders' total per customer", 2),
        ("last 2 orders total per customer", 2),
        ("most recent 2 orders total per customer", 2),
        ("latest 2 orders per customer total", 2),
        ("latest 2 orders ordered total per customer", 2),
        ("latest 2 total orders per customer", 2),
    ],
)
def test_an_asked_column_is_shown_or_the_question_is_refused(
    prepared: PreparedSchema,
    joins_shop_schema: ConnectionSettings,
    question: str,
    n: int,
) -> None:
    """Review round 3 and the narrow check: never the right orders without
    the asked amount ("total" is a word of total_amount)."""
    result = answer(prepared, question)
    if result.status == CANNOT_ANSWER:
        assert result.chosen is None, question
        return
    columns = result.chosen.version.candidate.output_columns
    assert "orders.total_amount" in columns, question
    expected = by_hand(joins_shop_schema, PER_CUSTOMER.format(direction="DESC", n=n))
    assert order_ids(joins_shop_schema, result) == expected, question


@pytest.mark.parametrize(
    "question",
    [
        "latest 2 orders per customer ordered",
        "latest 2 orders per customer id",
    ],
)
def test_phrasings_with_no_other_column_are_still_answered(
    prepared: PreparedSchema, joins_shop_schema: ConnectionSettings, question: str
) -> None:
    result = answer(prepared, question)
    assert result.status == ANSWERED, question
    expected = by_hand(joins_shop_schema, PER_CUSTOMER.format(direction="DESC", n=2))
    assert order_ids(joins_shop_schema, result) == expected, question


def test_ranking_by_total_is_refused_or_ranks_by_total_amount(
    prepared: PreparedSchema,
) -> None:
    """ "latest 2 orders by total per customer": never a ranking by date
    alone, and never without the amount."""
    result = answer(prepared, "latest 2 orders by total per customer")
    if result.status == CANNOT_ANSWER:
        assert result.chosen is None
        return
    assert "total_amount" in result.chosen.query.sql
    assert "orders.total_amount" in result.chosen.version.candidate.output_columns


def test_last_2_complaints_per_order_is_refused_or_strictly_right(
    prepared: PreparedSchema, joins_shop_schema: ConnectionSettings
) -> None:
    """A complaint with no order (1001) is in no order's group: strictly,
    only complaint 1000 is an answer. Never 1000 and 1001."""
    result = answer(prepared, "last 2 complaints per order")
    if result.status == CANNOT_ANSWER:
        assert result.chosen is None
        return
    index = result.chosen.version.candidate.output_columns.index("complaints.id")
    query = result.chosen.query
    with open_connection(joins_shop_schema) as connection:
        rows = connection.exec_driver_sql(query.sql, query.parameters).fetchall()
    assert sorted(row[index] for row in rows) == [1000]


ORDERED = "customer+orders[orders_customer_id_fkey:semi:customer]/v0/r:customer"
COMPLAINED = (
    "complaints+customer[complaints_customer_id_fkey:semi:customer]/v0/r:customer"
)


def test_a_deeper_match_never_joins_a_union_pair(prepared: PreparedSchema) -> None:
    built = {
        candidate.candidate_id: candidate
        for candidate in build_candidates(prepared.graph, 3, 1, 1, 1)
    }
    first, second = Match(built[ORDERED], 0.5, 1), Match(built[COMPLAINED], 0.5, 2)
    question = "customers who placed an order or made a complaint"
    hints = read_hints(question)
    values = extract_values(question, prepared.graph, hints)
    paired = expand_candidates(
        question, [first, second], hints, values, graph=prepared.graph
    )
    alone = expand_candidates(
        question, [first], hints, values, graph=prepared.graph, deeper=[second]
    )
    assert any(version.operators == ("union",) for version in paired)
    assert not any(version.operators == ("union",) for version in alone)
