"""A bare column name a mirror node copies is no second column (ANT-132).

ant9_staff has a self-referencing employee table, so the graph holds a
managers mirror with a copy of employee.name. "share of employees by name"
must still group by employee.name, and give the rows of the hand-written
query, also when two employees share a name (changed inside a transaction
that is always rolled back). On joins_shop, customer.name and employee.name
are two real columns, so "by name" stays refused. Never skipped: start the
database with `docker compose up -d`.
"""

import json
from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, create_engine

from brutal_sql.candidates import Candidate, build_candidates, fill_candidate
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import build_annotated_graph
from brutal_sql.flow.prepared_schema import DEFAULT_CAPS
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph
from brutal_sql.graph.annotations import annotations_from_json
from brutal_sql.runtime.operators import AggFillOperator, RatioOperator
from brutal_sql.runtime.operators.test_ratio import ratio_parameters
from brutal_sql.runtime.operators.test_ratio_sweep_postgres import normal

pytestmark = pytest.mark.postgres

S = "ant9_staff"
STAFF_ANNOTATIONS = {
    "format_version": 1,
    "schema_name": S,
    "tables": {
        "department": {"type": "dimension"},
        "employee": {"type": "entity"},
        "managers": {"type": "entity"},
    },
    "edges": {
        "employee_department_id_fkey": {
            "from_table": "employee",
            "to_table": "department",
            "verb_forward": "works in",
            "verb_backward": "employs",
            "role_name": None,
        },
        "employee_manager_id_fkey": {
            "from_table": "employee",
            "to_table": "managers",
            "verb_forward": "reports to",
            "verb_backward": "manages",
            "role_name": "manager",
        },
    },
}
BY_NAME = f"""SELECT name, COUNT(*)::numeric / SUM(COUNT(*)) OVER ()
    FROM {S}.employee GROUP BY 1"""
SAME_NAME = f"UPDATE {S}.employee SET name = 'bob' WHERE id = 4"
ANSWERED = ["share of employees by name", "share of employees by names"]


@pytest.fixture(scope="module")
def staff_graph(staff_schema: ConnectionSettings) -> Graph:
    annotations = annotations_from_json(json.dumps(STAFF_ANNOTATIONS))
    return build_annotated_graph(staff_schema, annotations)


@pytest.fixture(scope="module")
def staff_candidates(staff_graph: Graph) -> list[Candidate]:
    return build_candidates(staff_graph, *DEFAULT_CAPS[:4])


@pytest.fixture
def rolled_back(staff_schema: ConnectionSettings) -> Iterator[Connection]:
    """A connection to ant9_staff whose changes are always rolled back."""
    engine = create_engine(staff_schema.to_sqlalchemy_url())
    try:
        with engine.connect() as connection:
            transaction = connection.begin()
            try:
                yield connection
            finally:
                transaction.rollback()
    finally:
        engine.dispose()


def applied(graph: Graph, candidates: list[Candidate], question: str) -> list:
    """Return the candidates the ratio of question applies to."""
    operator, parameters = RatioOperator(graph), ratio_parameters(question)
    return [c for c in candidates if operator.applies_to(c, parameters)]


def ratio_rows(graph: Graph, connection: Connection, candidate, question: str):
    """Return the normalised rows of the ratio of question on candidate."""
    parameters = ratio_parameters(question)
    filled = fill_candidate(RatioOperator(graph).apply(candidate, parameters))
    return normal(connection.exec_driver_sql(filled.sql, filled.parameters).all())


@pytest.mark.parametrize("question", ANSWERED)
@pytest.mark.parametrize("change", ["", SAME_NAME])
def test_share_by_a_name_only_the_mirror_copies_equals_the_hand_written_query(
    staff_graph: Graph,
    staff_candidates: list[Candidate],
    rolled_back: Connection,
    question: str,
    change: str,
) -> None:
    if change:
        rolled_back.exec_driver_sql(change)
    expected = normal(rolled_back.exec_driver_sql(BY_NAME).all())
    assert len(expected) == (3 if change else 4)
    found = applied(staff_graph, staff_candidates, question)
    assert found, f"no candidate took {question!r}"
    for candidate in found:
        rows = ratio_rows(staff_graph, rolled_back, candidate, question)
        assert rows == expected, candidate.candidate_id


def test_the_share_by_name_groups_by_the_employee_column(
    staff_graph: Graph, staff_candidates: list[Candidate]
) -> None:
    question = ANSWERED[0]
    operator, parameters = RatioOperator(staff_graph), ratio_parameters(question)
    for candidate in applied(staff_graph, staff_candidates, question):
        ratio = operator.choose(candidate, parameters)
        assert ratio is not None
        assert ratio.form.group.expression == '"employee"."name"'


@pytest.mark.parametrize(
    "question",
    [
        "share of managers by name",
        "share of employees by name in sales",
        "share of employees in sales by name",
        "share of employees by employee name in sales",
    ],
)
def test_a_mirror_group_or_a_dropped_filter_is_refused(
    staff_graph: Graph, staff_candidates: list[Candidate], question: str
) -> None:
    assert applied(staff_graph, staff_candidates, question) == [], question


@pytest.mark.parametrize(
    "question", ["share of quantity by name", "share of employees by name"]
)
def test_a_bare_name_two_real_columns_share_is_still_refused(
    joins_shop_schema: ConnectionSettings, question: str
) -> None:
    graph = annotated_shop(joins_shop_schema)
    agg_fill, candidates = AggFillOperator(graph), []
    for candidate in build_candidates(graph, *DEFAULT_CAPS[:4]):
        slots = [slot for slot in candidate.slots if slot.startswith("agg")]
        if slots and agg_fill.has_versions(candidate, {}):
            functions = {slot: "SUM" for slot in slots}
            candidate = agg_fill.apply(candidate, {"functions": functions})
        candidates.append(candidate)
    assert applied(graph, candidates, question) == [], question
    assert applied(graph, candidates, "share of quantity by title"), "control"
