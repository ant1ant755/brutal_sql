"""Rank rows within groups and keep the first N of each (M5.08).

rank_within_groups wraps a plain SELECT so each row gets its place inside
its group, and only the first N places are kept:

    SELECT * FROM (
    SELECT "orders"."id", "orders"."customer_id", "orders"."ordered_at",
    ROW_NUMBER() OVER (PARTITION BY "orders"."customer_id"
    ORDER BY "orders"."ordered_at" DESC NULLS LAST) AS "rn"      <- one line
    FROM "joins_shop"."orders" AS "orders"
    ) AS "ranked"
    WHERE "ranked"."rn" {op1} {value1}

N is never written into the SQL: "rn" is compared through a value slot,
{opN} {valueN}, whose only operator is "<=" and whose value is bound as a
query parameter (candidates/filling.py). The rank function and direction
come from allowlists, and the partition and order expressions are the
candidate's own SELECT expressions, never text from the question.

The result is not a plain SELECT (its first line ends in "("), so WHERE and
ORDER BY / LIMIT do not add clauses to it afterwards.
"""

import re

from brutal_sql.graph import TableColumn, ValueSlot, ValueType
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators.sql_clauses import (
    has_ordering,
    is_plain_select,
    require_direction,
)

ROW_NUMBER = "ROW_NUMBER"
RANK = "RANK"
RANK_FUNCTIONS = (ROW_NUMBER, RANK)
"""The only window functions that ever reach the SQL."""
RANKED = "ranked"
RANK_COLUMN = "rn"
RANK_OPERATOR = "<="
TIES_WORDING = re.compile(r"(?<!\w)ties(?!\w)", re.IGNORECASE)


def rank_function(question: str | None) -> str:
    """Return RANK when the question asks for ties, otherwise ROW_NUMBER.

    "latest 2 orders per customer, including ties" -> RANK. A question that
    is not a string gives ROW_NUMBER.
    """
    if isinstance(question, str) and TIES_WORDING.search(question):
        return RANK
    return ROW_NUMBER


def rank_slot(number: int) -> ValueSlot:
    """Return value slot number: "ranked"."rn" <= a bound whole number."""
    column = TableColumn(RANKED, RANK_COLUMN)
    return ValueSlot(f"value{number}", column, ValueType.NUMBER, (RANK_OPERATOR,))


def rank_within_groups(
    sql: str,
    function: str,
    partition_expression: str,
    order_expression: str,
    direction: str,
    slot: ValueSlot,
) -> str:
    """Return sql ranked within partition_expression, cut at the slot's value.

    Raises OperatorError if function is not ROW_NUMBER or RANK, direction is
    not ASC or DESC, an expression is blank, slot is not a rank slot, or sql
    is not a plain SELECT with no ordering.
    """
    direction = require_direction(direction)
    if function not in RANK_FUNCTIONS:
        raise OperatorError(f"function must be one of {RANK_FUNCTIONS}")
    _require_expressions(partition_expression, order_expression)
    if not isinstance(slot, ValueSlot) or slot.column != rank_slot(1).column:
        raise OperatorError("slot must be a rank slot made by rank_slot")
    if not is_plain_select(sql) or has_ordering(sql):
        raise OperatorError("only a plain SELECT with no ordering can be ranked")
    window = (
        f"{function}() OVER (PARTITION BY {partition_expression} "
        f"ORDER BY {order_expression} {direction} NULLS LAST) "
        f'AS "{RANK_COLUMN}"'
    )
    first_line, rest = (sql.split("\n", 1) + [""])[:2]
    inner = f"{first_line}, {window}" + (f"\n{rest}" if rest else "")
    condition = f"{slot.operator_placeholder} {slot.value_placeholder}"
    return (
        f'SELECT * FROM (\n{inner}\n) AS "{RANKED}"\n'
        f'WHERE "{RANKED}"."{RANK_COLUMN}" {condition}'
    )


def _require_expressions(*expressions: object) -> None:
    """Raise OperatorError unless every expression is a non-blank string."""
    if not all(isinstance(e, str) and e.strip() for e in expressions):
        raise OperatorError("partition and order expressions must be non-blank")
