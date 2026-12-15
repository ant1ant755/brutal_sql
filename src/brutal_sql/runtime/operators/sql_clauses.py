"""Add a condition to the outer WHERE or HAVING of a candidate's SQL (M5.05).

A candidate's SQL is one clause per line: SELECT, FROM, the JOIN lines, then
WHERE, GROUP BY, and so on. Derived and mirror subqueries sit inside one
FROM or JOIN line, so a clause is found by the start of a line only, never by
searching the text:

    SELECT "orders"."id", "orders"."total_amount"
    FROM "joins_shop"."orders" AS "orders"
    WHERE "orders"."total_amount" {op1} {value1}       <- added

When the clause is already there (a SEMI edge's WHERE EXISTS), the condition
is joined to it with AND. A WITH RECURSIVE template has WHERE lines inside
its CTE, so it is not changed here (is_plain_select is False for it).
"""

from brutal_sql.runtime.operator import OperatorError

SELECT = "SELECT "
CLAUSE_ORDER = ("WHERE", "GROUP BY", "HAVING", "ORDER BY", "LIMIT")
"""The outer clauses after FROM and JOIN, in the order SQL needs them."""
CONDITION_CLAUSES = ("WHERE", "HAVING")


def is_plain_select(sql: str) -> bool:
    """Return True if sql is one outer SELECT, not a WITH query.

    Raises OperatorError if sql is not a string.
    """
    if not isinstance(sql, str):
        raise OperatorError(f"sql must be a string, got {type(sql).__name__}")
    return sql.startswith(SELECT)


def add_condition(sql: str, clause: str, condition: str) -> str:
    """Return sql with condition added to its outer WHERE or HAVING clause.

    clause is "WHERE" or "HAVING". An existing clause line gets " AND
    <condition>"; otherwise a new line goes before the first later clause
    (GROUP BY, HAVING, ORDER BY, LIMIT), or at the end. Raises OperatorError
    if clause is not WHERE or HAVING, condition is blank, or sql is not a
    plain SELECT.
    """
    if clause not in CONDITION_CLAUSES:
        raise OperatorError(f"clause must be one of {CONDITION_CLAUSES}")
    if not isinstance(condition, str) or not condition.strip():
        raise OperatorError("condition must be a non-blank string")
    if not is_plain_select(sql):
        raise OperatorError("only a plain SELECT can take a condition")
    lines = sql.split("\n")
    for index, line in enumerate(lines):
        if _clause_of(line) == clause:
            lines[index] = f"{line} AND {condition}"
            return "\n".join(lines)
    lines.insert(_insert_position(lines, clause), f"{clause} {condition}")
    return "\n".join(lines)


def _clause_of(line: str) -> str | None:
    """Return the outer clause a line starts, or None for SELECT, FROM, JOIN."""
    for clause in CLAUSE_ORDER:
        if line.startswith(clause + " "):
            return clause
    return None


def _insert_position(lines: list[str], clause: str) -> int:
    """Return the index of the first line whose clause comes after clause."""
    later = CLAUSE_ORDER[CLAUSE_ORDER.index(clause) + 1 :]
    for index, line in enumerate(lines):
        if _clause_of(line) in later:
            return index
    return len(lines)
