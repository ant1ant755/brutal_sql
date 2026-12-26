"""Tests for the tie-breaks of the ranking SQL (ANT-130)."""

import pytest

from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators.ranking_sql import RANK
from brutal_sql.runtime.operators.test_ranking_sql import ranked


def test_tie_breaks_follow_the_order_expression_each_ascending() -> None:
    sql = ranked(tie_breaks=('"orders"."id"', '"orders"."customer_id"'))
    assert (
        'ORDER BY "orders"."ordered_at" DESC NULLS LAST, "orders"."id" ASC, '
        '"orders"."customer_id" ASC) AS "rn"'
    ) in sql


def test_no_tie_breaks_leave_the_order_alone() -> None:
    assert ranked(tie_breaks=()) == ranked()
    assert '"orders"."ordered_at" ASC NULLS LAST) AS "rn"' in ranked(
        function=RANK, direction="ASC"
    )


@pytest.mark.parametrize(
    ("tie_breaks", "message"),
    [
        (["orders.id"], "tie_breaks must be a tuple"),
        ("orders.id", "tie_breaks must be a tuple"),
        (("",), "non-blank"),
        (("  ",), "non-blank"),
        ((None,), "non-blank"),
    ],
)
def test_bad_tie_breaks_raise(tie_breaks: object, message: str) -> None:
    with pytest.raises(OperatorError, match=message):
        ranked(tie_breaks=tie_breaks)
