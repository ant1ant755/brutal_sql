"""Add a condition to the outer WHERE or HAVING of a candidate's SQL (M5.05).

A candidate's SQL is one clause per line: SELECT, FROM, the JOIN lines, then
WHERE, GROUP BY, and so on. Derived and mirror subqueries sit inside one
FROM or JOIN line, so a clause is found by the start of a line only, never by
searching the text:

    SELECT "orders"."id", "orders"."total_amount"
    FROM "joins_shop"."orders" AS "orders"
    WHERE "orders"."total_amount" {op1} {value1}       <- added

When the clause is already there (a SEMI edge's WHERE EXISTS), the condition
is joined to it with AND.

add_order_limit (M5.07) sorts the rows and keeps the first n, with ties:

    ORDER BY "orders"."ordered_at" DESC NULLS LAST
    FETCH FIRST 2 ROWS WITH TIES

The rule this relies on: an outer clause starts a line, and a subquery stays
on one line. A template that breaks it is not a plain SELECT and is never
changed here: a WITH query (its CTE has WHERE lines), a set operation (a
line starting UNION, INTERSECT or EXCEPT, where a WHERE would filter only
the last branch), or a query wrapped over several lines (a line ending in
"(" or starting with ")").
"""

import re

from brutal_sql.runtime.operator import OperatorError

SELECT = "SELECT "
CLAUSE_ORDER = ("WHERE", "GROUP BY", "HAVING", "ORDER BY", "LIMIT")
"""The outer clauses after FROM and JOIN, in the order SQL needs them."""
CONDITION_CLAUSES = ("WHERE", "HAVING")
ORDERING_CLAUSES = ("ORDER BY", "LIMIT", "OFFSET", "FETCH")
"""Outer clauses that already sort or cut the rows (M5.07)."""
DIRECTIONS = ("ASC", "DESC")
"""The only sort directions that ever reach the SQL."""
BIGINT_MAX = 2**63 - 1
"""The largest row count FETCH FIRST takes in Postgres."""
SET_OPERATIONS = ("UNION", "INTERSECT", "EXCEPT")
LEFT_JOIN = "LEFT JOIN "
ALIAS = re.compile(r' AS "((?:[^"]|"")+)"')
JOIN_LINE = re.compile(r"(?:[A-Z]+ )*JOIN ")
QUOTED_NAME = re.compile(r'"(?:[^"]|"")*"')
WINDOW = re.compile(r"(?<![\w\"])OVER\s*\(", re.IGNORECASE)


def is_plain_select(sql: str) -> bool:
    """Return True if sql is one outer SELECT with one clause per line.

    False for a WITH query, a set operation, or a query wrapped over several
    lines. Raises OperatorError if sql is not a string.
    """
    if not isinstance(sql, str):
        raise OperatorError(f"sql must be a string, got {type(sql).__name__}")
    if not sql.startswith(SELECT):
        return False
    return not any(
        line.startswith(SET_OPERATIONS + (")",)) or line.rstrip().endswith("(")
        for line in sql.split("\n")
    )


def selects_a_window(sql: str) -> bool:
    """Return True if the outer SELECT line holds a window (OVER (...)).

    A window is computed over the rows left after WHERE and HAVING, so a
    filter added after it changes its value (a ratio's share over all
    groups, M5.11). Quoted names are skipped. Only the first line is read:
    every template writes its whole outer SELECT list on its first line
    (output_items relies on the same rule). Raises OperatorError if sql
    is not a string.
    """
    if not isinstance(sql, str):
        raise OperatorError(f"sql must be a string, got {type(sql).__name__}")
    first_line = QUOTED_NAME.sub('""', sql.split("\n", 1)[0])
    return WINDOW.search(first_line) is not None


def left_joined_tables(sql: str) -> set[str]:
    """Return the aliases joined with LEFT JOIN in the outer query.

    These are the tables on the nullable side, including those inside a
    bracketed LEFT JOIN (...). Aliases inside a (SELECT ...) subquery are
    local to it and left out. Raises OperatorError if sql is not a string.
    """
    if not isinstance(sql, str):
        raise OperatorError(f"sql must be a string, got {type(sql).__name__}")
    return {
        alias.replace('""', '"')
        for line in sql.split("\n")
        if line.startswith(LEFT_JOIN)
        for alias in ALIAS.findall(_without_subqueries(line))
    }


def joined_tables(sql: str) -> set[str]:
    """Return the aliases of the outer FROM and JOIN lines of sql.

    Aliases inside a (SELECT ...) subquery are local to it and left out;
    a WHERE EXISTS line adds no rows and is not read. Raises OperatorError
    if sql is not a string.
    """
    if not isinstance(sql, str):
        raise OperatorError(f"sql must be a string, got {type(sql).__name__}")
    return {
        alias.replace('""', '"')
        for line in sql.split("\n")
        if line.startswith("FROM ") or JOIN_LINE.match(line)
        for alias in ALIAS.findall(_without_subqueries(line))
    }


def _without_subqueries(line: str) -> str:
    """Return line with every (SELECT ...) group, quotes respected, removed."""
    kept, depth, quoted = [], 0, False
    for index, character in enumerate(line):
        if character == '"':
            quoted = not quoted
        elif not quoted and depth == 0 and line.startswith("(SELECT ", index):
            depth = 1
            continue
        elif not quoted and depth and character in "()":
            depth += 1 if character == "(" else -1
            continue
        if depth == 0:
            kept.append(character)
    return "".join(kept)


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


def has_group_by(sql: str) -> bool:
    """Return True if sql has an outer GROUP BY line.

    Raises OperatorError if sql is not a string.
    """
    if not isinstance(sql, str):
        raise OperatorError(f"sql must be a string, got {type(sql).__name__}")
    return any(_clause_of(line) == "GROUP BY" for line in sql.split("\n"))


def has_ordering(sql: str) -> bool:
    """Return True if sql has an outer ORDER BY, LIMIT, OFFSET or FETCH line.

    Raises OperatorError if sql is not a string.
    """
    if not isinstance(sql, str):
        raise OperatorError(f"sql must be a string, got {type(sql).__name__}")
    starts = tuple(f"{clause} " for clause in ORDERING_CLAUSES)
    return any(line.startswith(starts) for line in sql.split("\n"))


def require_direction(direction: object) -> str:
    """Return direction if it is "ASC" or "DESC"; raise OperatorError if not."""
    if type(direction) is not str or direction not in DIRECTIONS:
        raise OperatorError(f"direction must be one of {DIRECTIONS}")
    return direction


def require_row_count(n: object) -> int:
    """Return n if it is a whole number from 1 to BIGINT_MAX.

    bool, float and str are refused, so only a checked int literal can reach
    the SQL. Raises OperatorError, naming the type only.
    """
    if type(n) is not int or not 1 <= n <= BIGINT_MAX:
        raise OperatorError(
            f"n must be a whole number from 1 to {BIGINT_MAX}, got "
            f"{type(n).__name__} outside that range or of the wrong type"
        )
    return n


def add_order_limit(sql: str, expression: str, direction: str, n: int) -> str:
    """Return sql sorted by expression, keeping the first n rows and their ties.

    Adds "ORDER BY <expression> <direction> NULLS LAST" and "FETCH FIRST <n>
    ROWS WITH TIES" as the last lines. NULLS LAST keeps rows with no value
    from coming first under DESC. Raises OperatorError if direction is not
    ASC or DESC, n is not a whole number of at least 1, expression is blank,
    or sql is not a plain SELECT or already sorts or cuts its rows.
    """
    direction = require_direction(direction)
    n = require_row_count(n)
    if not isinstance(expression, str) or not expression.strip():
        raise OperatorError("expression must be a non-blank string")
    if not is_plain_select(sql) or has_ordering(sql):
        raise OperatorError("only a plain SELECT with no ordering can be sorted")
    return (
        f"{sql}\nORDER BY {expression} {direction} NULLS LAST"
        f"\nFETCH FIRST {n} ROWS WITH TIES"
    )
