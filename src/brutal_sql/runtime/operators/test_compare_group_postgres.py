"""Definition of done for ANT-101: compare with a per-group value, on Postgres.

Never skipped: start the database with `docker compose up -d`.

Form 1 on joins_shop: customer 1 has orders 10 (7.00) and 11 (7.50), an
average of 7.25; customer 3 has order 12 alone. So order 11 is above its
customer's average and order 10 below; order 12 is neither.

Form 2 on a LeetCode #181 employee table (employee_181 below): Joe (70000)
reports to Sam (60000), Henry (80000) to Max (90000). Only Joe earns more
than his manager.
"""

import dataclasses
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Connection, create_engine

from brutal_sql.candidates import Candidate, build_candidates, fill_candidate
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.annotated_graph import build_annotated_graph
from brutal_sql.flow.fetch_schema_graph import fetch_schema_graph
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph, draft_annotations
from brutal_sql.runtime.operators import CompareGroupOperator
from brutal_sql.runtime.operators.test_compare_group import compare_group_parameters
from brutal_sql.runtime.operators.test_compare_group_columns import column_parameters
from brutal_sql.runtime.operators.test_order_limit_postgres import find
from brutal_sql.sql.test_join_builder_postgres import open_connection

pytestmark = pytest.mark.postgres

ORDER_COLUMNS = ("orders.id", "orders.customer_id", "orders.total_amount")
CUSTOMER_ORDERS = "customer+orders[orders_customer_id_fkey:inner:]"
ITEM_ORDERS = "order_items+orders[order_items_order_id_fkey:inner:]"
ABOVE = "orders with total amount above average per customer"
HAND_WRITTEN = """SELECT o.id, o.customer_id, o.total_amount
FROM joins_shop.orders AS o
WHERE o.total_amount {} (SELECT AVG(g.total_amount) FROM joins_shop.orders AS g
                       WHERE g.customer_id = o.customer_id)"""
EMPLOYEE_SCHEMA = "ant101_employee_181"
EMPLOYEE_DDL = [
    f"DROP SCHEMA IF EXISTS {EMPLOYEE_SCHEMA} CASCADE",
    f"CREATE SCHEMA {EMPLOYEE_SCHEMA}",
    f"""CREATE TABLE {EMPLOYEE_SCHEMA}.employee (
        id integer PRIMARY KEY, name text, salary integer,
        manager_id integer REFERENCES {EMPLOYEE_SCHEMA}.employee (id))""",
    f"""INSERT INTO {EMPLOYEE_SCHEMA}.employee VALUES (1, 'Joe', 70000, 3),
        (2, 'Henry', 80000, 4), (3, 'Sam', 60000, NULL), (4, 'Max', 90000, NULL)""",
]
SALARY_COLUMNS = ("employee.name", "employee.salary", "managers.salary")


@pytest.fixture(scope="module")
def shop_graph(joins_shop_schema: ConnectionSettings) -> Graph:
    return annotated_shop(joins_shop_schema)


@pytest.fixture(scope="module")
def shop_candidates(shop_graph: Graph) -> list[Candidate]:
    return build_candidates(shop_graph, 2, 1, 1, 1)


@pytest.fixture(scope="module")
def employee_181(
    postgres_settings: ConnectionSettings,
) -> Iterator[ConnectionSettings]:
    """Create the LeetCode #181 employee table, then drop it (local container)."""
    settings = dataclasses.replace(postgres_settings, schema_name=EMPLOYEE_SCHEMA)
    engine = create_engine(settings.to_sqlalchemy_url())
    try:
        with engine.begin() as connection:
            for statement in EMPLOYEE_DDL:
                connection.exec_driver_sql(statement)
        yield settings
        with engine.begin() as connection:
            connection.exec_driver_sql(EMPLOYEE_DDL[0])
    finally:
        engine.dispose()


def employee_annotations(graph: Graph) -> dict[str, Any]:
    """Return the #181 annotations: entity tables, "reports to" / "manages"."""
    annotations: dict[str, Any] = draft_annotations(graph)
    for entry in annotations["tables"].values():
        entry["type"] = "entity"
    for entry in annotations["edges"].values():
        entry.update(verb_forward="reports to", verb_backward="manages")
        entry.update(role_name="manager")
    return annotations


@pytest.fixture(scope="module")
def employee_graph(employee_181: ConnectionSettings) -> Graph:
    annotations = employee_annotations(fetch_schema_graph(employee_181))
    return build_annotated_graph(employee_181, annotations)


@pytest.fixture(scope="module")
def employee_candidates(employee_graph: Graph) -> list[Candidate]:
    return build_candidates(employee_graph, 2, 3, 1, 1)


def run_compared(
    settings: ConnectionSettings, graph: Graph, candidate: Candidate, parameters: dict
) -> list[tuple]:
    """Apply the operator, fill the candidate and return its rows."""
    compared, values = CompareGroupOperator(graph).apply_with_values(
        candidate, parameters
    )
    filled = fill_candidate(compared, values=values)
    with open_connection(settings) as connection:
        return connection.exec_driver_sql(filled.sql, filled.parameters).fetchall()


def hand_written(connection: Connection, comparison: str) -> list[tuple]:
    """Return the rows of the hand-written per-customer average query."""
    return connection.exec_driver_sql(HAND_WRITTEN.format(comparison)).fetchall()


def test_above_customer_average_matches_hand_written_query(
    joins_shop_schema: ConnectionSettings,
    shop_graph: Graph,
    shop_candidates: list[Candidate],
) -> None:
    orders = find(shop_candidates, "orders[]", ORDER_COLUMNS)
    parameters = compare_group_parameters(ABOVE)
    rows = run_compared(joins_shop_schema, shop_graph, orders, parameters)
    with open_connection(joins_shop_schema) as connection:
        expected = hand_written(connection, ">")
    assert sorted(row[:3] for row in rows) == sorted(expected)
    assert [row[0] for row in rows] == [11]


def test_below_customer_average_matches_hand_written_query(
    joins_shop_schema: ConnectionSettings,
    shop_graph: Graph,
    shop_candidates: list[Candidate],
) -> None:
    orders = find(shop_candidates, "orders[]", ORDER_COLUMNS)
    question = "orders with total amount below average per customer"
    rows = run_compared(
        joins_shop_schema, shop_graph, orders, compare_group_parameters(question)
    )
    with open_connection(joins_shop_schema) as connection:
        expected = hand_written(connection, "<")
    assert sorted(row[:3] for row in rows) == sorted(expected)
    assert [row[0] for row in rows] == [10]


def test_customer_joined_to_orders_keeps_the_same_rows(
    joins_shop_schema: ConnectionSettings,
    shop_graph: Graph,
    shop_candidates: list[Candidate],
) -> None:
    joined = find(shop_candidates, CUSTOMER_ORDERS, ("customer.id",) + ORDER_COLUMNS)
    parameters = compare_group_parameters(ABOVE)
    rows = run_compared(joins_shop_schema, shop_graph, joined, parameters)
    assert [row[1] for row in rows] == [11]


def test_fanned_out_or_left_joined_orders_are_not_compared(
    shop_graph: Graph, shop_candidates: list[Candidate]
) -> None:
    operator = CompareGroupOperator(shop_graph)
    parameters = compare_group_parameters(ABOVE)
    item_orders = [
        c
        for c in shop_candidates
        if c.tree_key == ITEM_ORDERS and "orders.total_amount" in c.output_columns
    ]
    left = [c for c in shop_candidates if c.tree_key.startswith("customer+orders")]
    left = [c for c in left if "LEFT JOIN" in c.sql_template]
    assert item_orders and left
    for candidate in item_orders + left:
        assert operator.applies_to(candidate, parameters) is False, candidate.tree_key


def test_employees_earning_more_than_their_manager(
    employee_181: ConnectionSettings,
    employee_graph: Graph,
    employee_candidates: list[Candidate],
) -> None:
    salaries = next(
        c for c in employee_candidates if c.output_columns[-3:] == SALARY_COLUMNS
    )
    question = "employee with salary greater than managers salary"
    parameters = column_parameters(question)
    rows = run_compared(employee_181, employee_graph, salaries, parameters)
    name = salaries.output_columns.index("employee.name")
    assert [row[name] for row in rows] == ["Joe"]
    compared = CompareGroupOperator(employee_graph).apply(salaries, parameters)
    assert compared.sentence.endswith("with salary greater than managers salary.")


def test_columns_of_different_types_are_never_compared_on_postgres(
    employee_graph: Graph, employee_candidates: list[Candidate]
) -> None:
    operator = CompareGroupOperator(employee_graph)
    questions = [
        "employee with name greater than managers name",
        "employee with salary greater than managers name",
        "employee with name equal to managers salary",
        "employee with id greater than managers id",
    ]
    for question in questions:
        parameters = column_parameters(question)
        applied = [c for c in employee_candidates if operator.applies_to(c, parameters)]
        assert applied == [], question


def test_every_salary_comparison_runs(
    employee_181: ConnectionSettings,
    employee_graph: Graph,
    employee_candidates: list[Candidate],
) -> None:
    operator = CompareGroupOperator(employee_graph)
    parameters = column_parameters("employee with salary greater than managers salary")
    applied = [c for c in employee_candidates if operator.applies_to(c, parameters)]
    assert applied
    for candidate in applied:
        rows = run_compared(employee_181, employee_graph, candidate, parameters)
        assert len(rows) == 1, candidate.candidate_id
