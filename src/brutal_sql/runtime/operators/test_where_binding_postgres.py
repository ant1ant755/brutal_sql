"""ANT-96: WHERE binds the open value slot of a joins_shop value-slot candidate.

Never skipped: start the database with `docker compose up -d`.
"""

import pytest

from brutal_sql.candidates import build_candidates, fill_candidate
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.derived_defaults import extend_with_derived_nodes
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.runtime import extract_values
from brutal_sql.runtime.operators import WhereOperator
from brutal_sql.sql.test_join_builder_postgres import open_connection

pytestmark = pytest.mark.postgres

MORE_THAN_N_ORDERS = "customer with number of orders greater than ___."


def test_more_than_1_orders_binds_the_slot_and_finds_alice(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = extend_with_derived_nodes(annotated_shop(joins_shop_schema))
    candidates = build_candidates(graph, 2, 1, 1, 1, searchable=True)
    open_candidate = next(c for c in candidates if c.sentence == MORE_THAN_N_ORDERS)
    question = "customers with more than 1 orders"
    parameters = {"value": extract_values(question, graph)[0], "question": question}
    bound, values = WhereOperator(graph).apply_with_values(open_candidate, parameters)
    assert bound.sql_template == open_candidate.sql_template
    assert bound.sentence == "customer with number of orders greater than 1."
    assert values == {"value1": 1}
    filled = fill_candidate(bound, values=values)
    with open_connection(joins_shop_schema) as connection:
        rows = connection.exec_driver_sql(filled.sql, filled.parameters).fetchall()
    assert [row[0] for row in rows] == [1]


def test_a_value_of_another_comparison_leaves_the_candidate_alone(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = extend_with_derived_nodes(annotated_shop(joins_shop_schema))
    candidates = build_candidates(graph, 2, 1, 1, 1, searchable=True)
    open_candidate = next(c for c in candidates if c.sentence == MORE_THAN_N_ORDERS)
    question = "customers with at most 1 orders"
    parameters = {"value": extract_values(question, graph)[0], "question": question}
    assert WhereOperator(graph).applies_to(open_candidate, parameters) is False


def test_values_named_for_other_columns_leave_open_slots_alone(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = extend_with_derived_nodes(annotated_shop(joins_shop_schema))
    candidates = build_candidates(graph, 2, 1, 1, 1, searchable=True)
    complaints = next(
        c
        for c in candidates
        if c.sentence == "customer with number of complaints greater than ___."
    )
    recursive = [c for c in candidates if c.sql_template.startswith("WITH")]
    assert recursive
    operator = WhereOperator(graph)
    for question, targets in (
        ("orders with total amount more than 100", [complaints]),
        ("employees with salary 50000", recursive),
    ):
        value = extract_values(question, graph)[0]
        parameters = {"value": value, "question": question}
        for candidate in targets:
            assert not operator.applies_to(candidate, parameters), question
