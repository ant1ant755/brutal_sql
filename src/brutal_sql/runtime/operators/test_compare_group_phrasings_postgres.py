"""PR #102 review on Postgres: NULL partitions and the ticket's own phrasings.

Never skipped: start the database with `docker compose up -d`.

On the #181 table (conftest.py) Sam and Max have no manager: they belong to
no "manager group", so "salary above average per manager" keeps no one, as
the hand-written query says. Joe and Henry are each alone in their group.
"""

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.graph import Graph
from brutal_sql.runtime.operators import CompareGroupOperator
from brutal_sql.runtime.operators.conftest import EMPLOYEE_SCHEMA
from brutal_sql.runtime.operators.group_value import possessive_group_hint
from brutal_sql.runtime.operators.test_compare_group import compare_group_parameters
from brutal_sql.runtime.operators.test_compare_group_columns import column_parameters
from brutal_sql.runtime.operators.test_compare_group_postgres import (
    ORDER_COLUMNS,
    hand_written,
    run_compared,
)
from brutal_sql.runtime.operators.test_order_limit_postgres import find
from brutal_sql.sql.test_join_builder_postgres import open_connection

pytestmark = pytest.mark.postgres

PER_MANAGER = """SELECT e.id FROM {schema}.employee AS e
WHERE e.salary {op} (SELECT AVG(g.salary) FROM {schema}.employee AS g
                     WHERE g.manager_id = e.manager_id)"""


def per_manager_rows(settings: ConnectionSettings, comparison: str) -> list[int]:
    """Return the ids of the hand-written per-manager average query."""
    sql = PER_MANAGER.format(schema=EMPLOYEE_SCHEMA, op=comparison)
    with open_connection(settings) as connection:
        return sorted(row[0] for row in connection.exec_driver_sql(sql))


@pytest.mark.parametrize(("word", "comparison"), [("above", ">"), ("below", "<")])
def test_a_null_partition_is_no_group(
    employee_181: ConnectionSettings,
    employee_graph: Graph,
    employee_candidates: list[Candidate],
    word: str,
    comparison: str,
) -> None:
    question = f"employees with salary {word} average per manager"
    parameters = compare_group_parameters(question)
    operator = CompareGroupOperator(employee_graph)
    applied = [c for c in employee_candidates if operator.applies_to(c, parameters)]
    assert applied
    assert per_manager_rows(employee_181, comparison) == []
    for candidate in applied:
        rows = run_compared(employee_181, employee_graph, candidate, parameters)
        assert rows == [], candidate.candidate_id


def test_earning_more_than_their_manager_finds_joe(
    employee_181: ConnectionSettings,
    employee_graph: Graph,
    employee_candidates: list[Candidate],
) -> None:
    parameters = column_parameters("employees earning more than their manager")
    operator = CompareGroupOperator(employee_graph)
    applied = [c for c in employee_candidates if operator.applies_to(c, parameters)]
    assert applied
    for candidate in applied:
        rows = run_compared(employee_181, employee_graph, candidate, parameters)
        index = candidate.output_columns.index("employee.salary")
        assert [row[index] for row in rows] == [70000], candidate.candidate_id


@pytest.mark.parametrize(
    ("question", "comparison", "ids"),
    [
        ("orders above the customer's average amount", ">", [11]),
        ("orders below their customer's average total amount", "<", [10]),
    ],
)
def test_the_customers_average_matches_hand_written_query(
    joins_shop_schema: ConnectionSettings,
    shop_graph: Graph,
    shop_candidates: list[Candidate],
    question: str,
    comparison: str,
    ids: list[int],
) -> None:
    orders = find(shop_candidates, "orders[]", ORDER_COLUMNS)
    parameters = {"hint": possessive_group_hint(question), "question": question}
    rows = run_compared(joins_shop_schema, shop_graph, orders, parameters)
    with open_connection(joins_shop_schema) as connection:
        expected = hand_written(connection, comparison)
    assert sorted(row[:3] for row in rows) == sorted(expected)
    assert [row[0] for row in rows] == ids
