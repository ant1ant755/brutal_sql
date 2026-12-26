"""Every day-gap filter on joins_shop at the default caps is right (ANT-122).

Never skipped: start the database with `docker compose up -d`. All
candidates of the default caps (5 tables, 2 attributes, 2 GROUP BY columns,
2 aggregates) are built, as in test_window_sweep_postgres.py. Wherever the
window operator applies with a "day_gap", its rows must equal a
hand-written query: the row table's ids when its key is in the output,
else its (date, gap) pairs. A refused candidate is fine; a wrong answer is
not. Each question must apply to at least one candidate, and its
hand-written rows must not be empty and must differ from the unfiltered
rows, so a filter that does nothing cannot pass. The sweep runs on
joins_shop as it is and again with tied times and gaps of exactly 30 and 20
days added in a transaction that is rolled back. Phrases that are not the
form never apply with a "day_gap".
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
from brutal_sql.runtime import extract_values, read_hints
from brutal_sql.runtime.operators import WindowOperator
from brutal_sql.runtime.operators.test_window_day_gap_operator import NOT_THE_FORM
from brutal_sql.runtime.operators.window_day_gap import DAY_GAP

pytestmark = pytest.mark.postgres

S = "joins_shop"
SECONDS = "* INTERVAL '1 second'"
TIES = [
    f"""INSERT INTO {S}.orders VALUES
        (13, 1, TIMESTAMPTZ '2026-02-10' + 2592000 {SECONDS}, 3.00),
        (14, 1, TIMESTAMPTZ '2026-02-10' + 2592000 {SECONDS}, 1.00),
        (15, 3, NULL, 2.00),
        (16, 3, TIMESTAMPTZ '2026-03-15' + 172800 {SECONDS}, 4.00)""",
    f"""INSERT INTO {S}.complaints VALUES
        (1002, 3, NULL, TIMESTAMPTZ '2026-02-01' + 1728000 {SECONDS})""",
]
"""Order 13 is exactly 30 days after order 11, order 14 ties with it, order
15 has no date; complaint 1002 is exactly 20 days after complaint 1001."""
VARIANTS = ("as_is", "ties")
DATE_OF = {"orders": "orders.ordered_at", "complaints": "complaints.created_at"}


def gap(condition: str, partition: str = "", table: str = "orders") -> str:
    """Return the hand-written rows (id, date, gap) whose gap meets condition."""
    date = "created_at" if table == "complaints" else "ordered_at"
    over = f"PARTITION BY {partition} " if partition else ""
    return f"""SELECT * FROM (SELECT id, {date}, EXTRACT(EPOCH FROM {date}
        - LAG({date}) OVER ({over}ORDER BY {date}, id)) / 86400 AS v
        FROM {S}.{table}) AS t WHERE {condition}"""


HAND_WRITTEN = {
    "orders placed more than 30 days after the previous order": (
        "orders",
        gap("v > 30"),
    ),
    "orders placed more than 30 days after their previous order per customer": (
        "orders",
        gap("v > 30", "customer_id"),
    ),
    "orders at least 30 days since the previous order per customer": (
        "orders",
        gap("v >= 30", "customer_id"),
    ),
    "orders at most 33 days after the previous order": ("orders", gap("v <= 33")),
    "orders less than 34 days since the previous orders": ("orders", gap("v < 34")),
    "complaints at least 20 days after the previous complaint": (
        "complaints",
        gap("v >= 20", table="complaints"),
    ),
}


@pytest.fixture(scope="module")
def graph(joins_shop_schema: ConnectionSettings) -> Graph:
    return annotated_shop(joins_shop_schema)


@pytest.fixture(scope="module")
def candidates(graph: Graph) -> list[Candidate]:
    return build_candidates(graph, *DEFAULT_CAPS[:4])


@pytest.fixture
def connection(joins_shop_schema: ConnectionSettings) -> Iterator[Connection]:
    engine = create_engine(joins_shop_schema.to_sqlalchemy_url())
    try:
        with engine.connect() as open_connection:
            yield open_connection
    finally:
        engine.dispose()


def day_gap_parameters(question: str, graph: Graph) -> dict:
    """Return the question's window hint and its first number as "day_gap"."""
    hint = next(h for h in read_hints(question) if h.operator == "window")
    parameters: dict = {"hint": hint, "question": question}
    values = extract_values(question, graph)
    if values:
        parameters[DAY_GAP] = values[0]
    return parameters


def number(value: object) -> object:
    """Return value rounded to 4 places if it is a number."""
    return round(float(value), 4) if isinstance(value, (Decimal, float)) else value


def shown(candidate: Candidate, rows: list, table: str, expected: bool) -> list:
    """Return rows as sorted (id, gap), or (date, gap) when the key is not in
    the candidate's output; expected rows are (id, date, gap)."""
    key = f"{table}.id"
    if key in candidate.output_columns:
        at = 0 if expected else candidate.output_columns.index(key)
        return sorted((row[at], number(row[-1])) for row in rows)
    at = 1 if expected else candidate.output_columns.index(DATE_OF[table])
    return sorted(((row[at], number(row[-1])) for row in rows), key=str)


def check(
    operator: WindowOperator,
    candidate: Candidate,
    parameters: dict,
    db: Connection,
    table: str,
    sql: str,
) -> None:
    """Assert the candidate's filtered rows equal the hand-written rows."""
    windowed, values = operator.apply_with_values(candidate, parameters)
    filled = fill_candidate(windowed, values=values)
    got = db.exec_driver_sql(filled.sql, filled.parameters).fetchall()
    expected = db.exec_driver_sql(sql).fetchall()
    assert shown(candidate, got, table, False) == shown(
        candidate, expected, table, True
    )


def with_variant(db: Connection, variant: str) -> None:
    """Add the tie rows for the "ties" variant (rolled back by the caller)."""
    if variant == "ties":
        for statement in TIES:
            db.exec_driver_sql(statement)


@pytest.mark.parametrize("variant", VARIANTS)
@pytest.mark.parametrize("question", sorted(HAND_WRITTEN))
def test_every_day_gap_at_the_default_caps_equals_the_hand_written_query(
    graph: Graph,
    candidates: list[Candidate],
    connection: Connection,
    question: str,
    variant: str,
) -> None:
    table, sql = HAND_WRITTEN[question]
    operator, parameters = WindowOperator(graph), day_gap_parameters(question, graph)
    applied = [c for c in candidates if operator.applies_to(c, parameters)]
    assert applied, f"no candidate took {question!r}"
    transaction = connection.begin()
    try:
        with_variant(connection, variant)
        filtered = connection.exec_driver_sql(sql).fetchall()
        everything = connection.exec_driver_sql(sql.split(" WHERE ")[0]).fetchall()
        assert filtered and len(filtered) < len(everything), "the filter does nothing"
        for candidate in applied:
            assert operator.choose(candidate, parameters).row_table == table
            check(operator, candidate, parameters, connection, table, sql)
    finally:
        transaction.rollback()


@pytest.mark.parametrize("question", NOT_THE_FORM)
def test_a_phrase_that_is_not_the_form_never_applies_with_a_day_gap(
    graph: Graph, candidates: list[Candidate], question: str
) -> None:
    operator, parameters = WindowOperator(graph), day_gap_parameters(question, graph)
    if DAY_GAP in parameters:
        assert not any(operator.applies_to(c, parameters) for c in candidates)
