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

With ROW_NUMBER the caller passes tie-breaks (the selected primary keys),
written after the order expression, each ASC, so tied rows always get the
same places (ANT-130).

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
    *,
    tie_breaks: tuple[str, ...] = (),
) -> str:
    """Return sql ranked within partition_expression, cut at the slot's value.

    tie_breaks are written after the order expression, each ASC, so rows
    tied on it always get the same places (ANT-130).

    Raises OperatorError if function is not ROW_NUMBER or RANK, direction is
    not ASC or DESC, an expression or tie-break is blank or tie_breaks is not
    a tuple, slot is not a rank slot, or sql is not a plain SELECT with no
    ordering.
    """
    direction = require_direction(direction)
    if function not in RANK_FUNCTIONS:
        raise OperatorError(f"function must be one of {RANK_FUNCTIONS}")
    _require_expressions(partition_expression, order_expression, tie_breaks)
    if not isinstance(slot, ValueSlot) or slot.column != rank_slot(1).column:
        raise OperatorError("slot must be a rank slot made by rank_slot")
    if not is_plain_select(sql) or has_ordering(sql):
        raise OperatorError("only a plain SELECT with no ordering can be ranked")
    keys = "".join(f", {key} ASC" for key in tie_breaks)
    order = f"{order_expression} {direction} NULLS LAST{keys}"
    window = (
        f"{function}() OVER (PARTITION BY {partition_expression} "
        f'ORDER BY {order}) AS "{RANK_COLUMN}"'
    )
    inner = _with_window(sql, window)
    condition = f"{slot.operator_placeholder} {slot.value_placeholder}"
    return (
        f'SELECT * FROM (\n{inner}\n) AS "{RANKED}"\n'
        f'WHERE "{RANKED}"."{RANK_COLUMN}" {condition}'
    )


def _with_window(sql: str, window: str) -> str:
    """Return sql with window added as the last item of its SELECT line."""
    first_line, rest = (sql.split("\n", 1) + [""])[:2]
    return f"{first_line}, {window}" + (f"\n{rest}" if rest else "")


def _require_expressions(partition: object, order: object, keys: object) -> None:
    """Raise OperatorError unless keys is a tuple and the partition, order
    and every key are non-blank strings."""
    if not isinstance(keys, tuple):
        raise OperatorError("tie_breaks must be a tuple of expressions")
    if not all(isinstance(e, str) and e.strip() for e in (partition, order, *keys)):
        raise OperatorError(
            "partition, order and tie-break expressions must be non-blank"
        )
