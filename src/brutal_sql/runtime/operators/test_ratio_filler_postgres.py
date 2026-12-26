"""Filler words after a share's group are no dropped filter (ANT-132 review).

"share of total amount by country in our shop" is answered on main; the
ANT-132 guard runs only on names the mirror fix opened, so these phrases
still apply and equal the hand-written query. Never skipped: start the
database with `docker compose up -d`.
"""

import pytest
from sqlalchemy import Connection

from brutal_sql.candidates import Candidate
from brutal_sql.graph import Graph
from brutal_sql.runtime.operators import test_ratio_group_column_postgres as ant131
from brutal_sql.runtime.operators.test_ratio_mirror_filters import FILLER
from brutal_sql.runtime.operators.test_ratio_sweep_postgres import normal

pytestmark = pytest.mark.postgres

graph, summed, rolled_back = ant131.graph, ant131.summed, ant131.rolled_back
applied, ratio_rows = ant131.applied, ant131.ratio_rows

S = "joins_shop"
BY_COUNTRY = {
    "total amount": f"""SELECT c.country,
        SUM(o.total_amount) / SUM(SUM(o.total_amount)) OVER ()
        FROM {S}.orders o JOIN {S}.customer c ON c.id = o.customer_id GROUP BY 1""",
    "quantity": f"""SELECT c.country,
        SUM(i.quantity)::numeric / SUM(SUM(i.quantity)) OVER ()
        FROM {S}.order_items i JOIN {S}.orders o ON o.id = i.order_id
        JOIN {S}.customer c ON c.id = o.customer_id GROUP BY 1""",
}


@pytest.mark.parametrize("question", FILLER)
def test_a_share_with_filler_words_equals_the_hand_written_query(
    graph: Graph, summed: list[Candidate], rolled_back: Connection, question: str
) -> None:
    measure = "total amount" if "total amount" in question else "quantity"
    expected = normal(rolled_back.exec_driver_sql(BY_COUNTRY[measure]).all())
    found = applied(graph, summed, question)
    assert found, f"no candidate took {question!r}"
    for candidate in found:
        rows = ratio_rows(graph, rolled_back, candidate, question)
        assert rows == expected, candidate.candidate_id


def test_a_share_with_a_real_filter_on_an_opened_name_stays_refused(
    graph: Graph, summed: list[Candidate]
) -> None:
    assert applied(graph, summed, "share of quantity by name in sales") == []
