"""A share "by order date" groups by the day of ordered_at (ANT-132).

joins_shop puts every order at midnight of its own day; each test moves
order 11 to the day of order 10 at another time, inside a transaction that
is always rolled back, so grouping by the exact timestamp gives two groups
where the day gives one. "by ordered at" keeps the exact timestamp. Never
skipped: start the database with `docker compose up -d`.
"""

import pytest
from sqlalchemy import Connection

from brutal_sql.candidates import Candidate
from brutal_sql.graph import Graph
from brutal_sql.runtime.operators import RatioOperator
from brutal_sql.runtime.operators import test_ratio_group_column_postgres as ant131
from brutal_sql.runtime.operators.test_ratio import ratio_parameters
from brutal_sql.runtime.operators.test_ratio_sweep_postgres import normal

pytestmark = pytest.mark.postgres

graph, summed, rolled_back = ant131.graph, ant131.summed, ant131.rolled_back
applied, ratio_rows = ant131.applied, ant131.ratio_rows

S = "joins_shop"
SAME_DAY = f"UPDATE {S}.orders SET ordered_at = '2026-01-05 15:00' WHERE id = 11"
ITEMS_ORDERS = f"""FROM {S}.order_items i JOIN {S}.orders o ON o.id = i.order_id"""
QUANTITY_SHARE = "SUM(i.quantity)::numeric / SUM(SUM(i.quantity)) OVER ()"
AMOUNT_SHARE = "SUM(o.total_amount) / SUM(SUM(o.total_amount)) OVER ()"
DAY = "date_trunc('day', o.ordered_at)"
BY_DAY = {
    "share of quantity by order date": (
        f"SELECT {DAY}, {QUANTITY_SHARE} {ITEMS_ORDERS} GROUP BY 1",
        [1.0],
    ),
    "share of quantity by order dates": (
        f"SELECT {DAY}, {QUANTITY_SHARE} {ITEMS_ORDERS} GROUP BY 1",
        [1.0],
    ),
    "share of total amount by order date": (
        f"SELECT {DAY}, {AMOUNT_SHARE} FROM {S}.orders o GROUP BY 1",
        [0.0, 1.0],
    ),
    "share of quantity by ordered at": (
        f"SELECT o.ordered_at, {QUANTITY_SHARE} {ITEMS_ORDERS} GROUP BY 1",
        [0.375, 0.625],
    ),
}


@pytest.mark.parametrize("question", sorted(BY_DAY))
def test_a_date_share_groups_by_the_day_and_equals_the_hand_written_query(
    graph: Graph,
    summed: list[Candidate],
    rolled_back: Connection,
    question: str,
) -> None:
    hand_written, shares = BY_DAY[question]
    rolled_back.exec_driver_sql(SAME_DAY)
    expected = normal(rolled_back.exec_driver_sql(hand_written).all())
    assert sorted(share for *_, share in expected) == shares
    found = applied(graph, summed, question)
    assert found, f"no candidate took {question!r}"
    for candidate in found:
        rows = ratio_rows(graph, rolled_back, candidate, question)
        assert rows == expected, candidate.candidate_id


def test_the_day_share_keeps_the_column_name(
    graph: Graph, summed: list[Candidate]
) -> None:
    question = "share of quantity by order date"
    operator, parameters = RatioOperator(graph), ratio_parameters(question)
    for candidate in applied(graph, summed, question):
        rewrite = operator.rewrite(candidate, parameters)
        first_line, *_, last_line = rewrite.sql_template.split("\n")
        day = 'date_trunc(\'day\', "orders"."ordered_at")'
        assert first_line.startswith(f'SELECT {day} AS "ordered_at", ')
        assert last_line == f"GROUP BY {day}"
        assert rewrite.output_columns == candidate.output_columns[:1] + ("ratio",)
