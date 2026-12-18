"""UNIONs on joins_shop at the default caps are right (ANT-104).

Never skipped: start the database with `docker compose up -d`. All
candidates of the default caps (5 tables, 2 attributes, 2 GROUP BY columns,
2 aggregates) are built, then a fixed sample is kept so the sweep stays
fast: from each join tree a UNION can take, its first SAMPLE_PER_TREE
candidates by id; and from each tree with a LEFT edge, its first candidate.
For each question, every ordered pair of the sample the UNION applies to
must give the rows of a hand-written query over its root: the same
columns, the same root rows. A pair that is refused is fine; a wrong
answer is not. Each question must apply to at least one pair, both
candidates of a pair always share their root, and no LEFT candidate is
ever taken.
"""

from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, create_engine

from brutal_sql.candidates import Candidate, build_candidates, fill_candidate
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.prepared_schema import DEFAULT_CAPS
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph
from brutal_sql.runtime import read_hints
from brutal_sql.runtime.operators import UnionOperator, union_shape

pytestmark = pytest.mark.postgres

S = "joins_shop"
ORDERED = f"r.id IN (SELECT customer_id FROM {S}.orders)"
COMPLAINED = f"r.id IN (SELECT customer_id FROM {S}.complaints)"
HAND_WRITTEN = {
    "Customers who placed an order or made a complaint": (
        "customer",
        f"{ORDERED} OR {COMPLAINED}",
        {1, 2, 3},
    ),
    "Orders that got a complaint or have order items": (
        "orders",
        f"""EXISTS (SELECT 1 FROM {S}.complaints m WHERE m.order_id = r.id)
        OR EXISTS (SELECT 1 FROM {S}.order_items i WHERE i.order_id = r.id)""",
        {10, 11},
    ),
    "Customers who placed an order or never made a complaint": (
        "customer",
        f"""{ORDERED} OR NOT EXISTS
        (SELECT 1 FROM {S}.complaints m WHERE m.customer_id = r.id)""",
        {1, 3},
    ),
    "Customers who placed an order with order items or made a complaint": (
        "customer",
        f"""EXISTS (SELECT 1 FROM {S}.orders o JOIN {S}.order_items i
        ON i.order_id = o.id WHERE o.customer_id = r.id) OR {COMPLAINED}""",
        {1, 2},
    ),
}
"""Question -> (root, the hand-written condition on root rows r, root keys)."""
SAMPLE_PER_TREE = 2
LEFT = ":left:"


@pytest.fixture(scope="module")
def graph(joins_shop_schema: ConnectionSettings) -> Graph:
    return annotated_shop(joins_shop_schema)


@pytest.fixture(scope="module")
def shaped(graph: Graph) -> list[Candidate]:
    """The fixed sample: SAMPLE_PER_TREE shaped candidates and one LEFT per tree."""
    built = sorted(
        build_candidates(graph, *DEFAULT_CAPS[:4]),
        key=lambda candidate: candidate.candidate_id,
    )
    taken: dict[str, int] = {}
    sample = []
    for candidate in built:
        limit = SAMPLE_PER_TREE if union_shape(graph, candidate) else 0
        if not candidate.is_aggregation and LEFT in candidate.tree_key:
            limit = max(limit, 1)
        if taken.get(candidate.tree_key, 0) < limit:
            taken[candidate.tree_key] = taken.get(candidate.tree_key, 0) + 1
            sample.append(candidate)
    return sample


def test_the_sample_holds_left_and_three_table_candidates(
    shaped: list[Candidate],
) -> None:
    keys = {candidate.tree_key for candidate in shaped}
    assert any(LEFT in key for key in keys)
    assert any(key.count("+") >= 2 and LEFT not in key for key in keys)


@pytest.fixture(scope="module")
def connection(joins_shop_schema: ConnectionSettings) -> Iterator[Connection]:
    engine = create_engine(joins_shop_schema.to_sqlalchemy_url())
    try:
        with engine.connect() as open_connection:
            yield open_connection
    finally:
        engine.dispose()


def hand_written(root: str, condition: str, columns: tuple[str, ...]) -> str:
    """Return the hand-written SELECT of these root columns under condition."""
    selected = ", ".join(f"r.{column.partition('.')[2]}" for column in columns)
    return f"SELECT {selected} FROM {S}.{root} r WHERE {condition}"


def applied_pairs(
    operator: UnionOperator, shaped: list[Candidate], question: str
) -> list[Candidate]:
    """Return the UNION of every ordered pair of shaped the question takes."""
    hint = next(h for h in read_hints(question) if h.operator == "union")
    found = []
    for first in shaped:
        for second in shaped:
            parameters = {"other": second, "hint": hint, "question": question}
            if first is not second and operator.applies_to(first, parameters):
                root = first.candidate_id.rpartition("/r:")[2]
                assert second.candidate_id.endswith("/r:" + root)
                assert LEFT not in first.tree_key + second.tree_key
                found.append(operator.apply(first, parameters))
    return found


@pytest.mark.parametrize("question", sorted(HAND_WRITTEN))
def test_every_sampled_union_equals_the_hand_written_query(
    graph: Graph, shaped: list[Candidate], connection: Connection, question: str
) -> None:
    root, condition, keys = HAND_WRITTEN[question]
    unions = applied_pairs(UnionOperator(graph), shaped, question)
    assert unions, f"no pair took {question!r}"
    for union in unions:
        sql = hand_written(root, condition, union.output_columns)
        expected = sorted(connection.exec_driver_sql(sql).fetchall())
        filled = fill_candidate(union)
        found = connection.exec_driver_sql(filled.sql, filled.parameters).fetchall()
        assert sorted(found) == expected, union.candidate_id
        assert {row[union.output_columns.index(f"{root}.id")] for row in found} == keys
