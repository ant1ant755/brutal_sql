"""The per-group value a row is compared with, and its allowlists (M5.10).

Form 1 compares a measure with its group's average, through a window:

    SELECT * FROM (
    SELECT "orders"."id", "orders"."customer_id", "orders"."total_amount",
    AVG("orders"."total_amount") OVER (PARTITION BY "orders"."customer_id")
    AS "group_avg"                                                <- one line
    FROM "joins_shop"."orders" AS "orders"
    ) AS "grouped"
    WHERE "grouped"."total_amount" > "grouped"."group_avg"

Form 2 compares two output columns of one row ("employee"."salary" >
"managers"."salary"); its comparison comes from a WHERE hint, turned into a
compare_group hint by column_hint, so the hint rules stay as they are.

Only these reach the SQL, each taken from the constants here, never from a
hint's text:

    form 1: ">" AVG  above average      "<" AVG  below average
    form 2: ">", ">=", "<", "<=", "="

The measure and partition expressions are the candidate's own SELECT
expressions, and the measure's outer name is its quoted column name.
"""

from types import MappingProxyType

from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators.sql_clauses import has_ordering, is_plain_select
from brutal_sql.sql.identifiers import quote_identifier

COMPARE_GROUP = "compare_group"
GROUP_AVERAGE = "AVG"
GROUP_AVERAGE_PAIRS = ((">", GROUP_AVERAGE), ("<", GROUP_AVERAGE))
"""The only (comparison, function) pairs of form 1."""
COLUMN_COMPARISONS = (">", ">=", "<", "<=", "=")
"""The only comparisons of form 2."""
GROUP_COLUMN = "group_avg"
GROUPED = "grouped"


def group_average_pair(comparison: object, function: object) -> tuple[str, str] | None:
    """Return the allowlisted form 1 pair, or None if it is not allowed."""
    if type(comparison) is not str or type(function) is not str:
        return None
    return next(
        (pair for pair in GROUP_AVERAGE_PAIRS if pair == (comparison, function)),
        None,
    )


def column_comparison(comparison: object) -> str | None:
    """Return the allowlisted form 2 comparison, or None if it is not allowed."""
    if type(comparison) is not str or comparison not in COLUMN_COMPARISONS:
        return None
    return COLUMN_COMPARISONS[COLUMN_COMPARISONS.index(comparison)]


def column_hint(hint: object) -> Hint | None:
    """Return a form 2 compare_group hint for a WHERE comparison hint.

    "salary greater than managers salary" (where ">") gives a compare_group
    hint with comparison ">" and no function, with the same words and rule.
    Any other hint, or a comparison not in COLUMN_COMPARISONS, gives None.
    """
    if not isinstance(hint, Hint) or hint.operator != "where":
        return None
    comparison = column_comparison(hint.parameters.get("comparison"))
    if comparison is None:
        return None
    parameters = MappingProxyType({"comparison": comparison})
    return Hint(COMPARE_GROUP, parameters, hint.words, hint.rule)


def average_within_groups(
    sql: str,
    measure: tuple[str, str],
    partition_expression: str,
    comparison: str,
) -> str:
    """Return sql keeping the rows whose measure is above or below its group's
    average. measure is (SELECT expression, column name).

    Raises OperatorError if comparison is not ">" or "<", an expression or
    name is blank, or sql is not a plain SELECT with no ordering.
    """
    pair = group_average_pair(comparison, GROUP_AVERAGE)
    if pair is None:
        raise OperatorError("comparison must be '>' or '<'")
    expression, name = measure
    if not all(
        isinstance(t, str) and t.strip() for t in (*measure, partition_expression)
    ):
        raise OperatorError("measure and partition must be non-blank")
    if not is_plain_select(sql) or has_ordering(sql):
        raise OperatorError("only a plain SELECT with no ordering can be grouped")
    window = (
        f"{pair[1]}({expression}) OVER (PARTITION BY {partition_expression}) "
        f"AS {quote_identifier(GROUP_COLUMN)}"
    )
    first_line, rest = (sql.split("\n", 1) + [""])[:2]
    inner = f"{first_line}, {window}" + (f"\n{rest}" if rest else "")
    grouped = quote_identifier(GROUPED)
    left = f"{grouped}.{quote_identifier(name)}"
    right = f"{grouped}.{quote_identifier(GROUP_COLUMN)}"
    return f"SELECT * FROM (\n{inner}\n) AS {grouped}\nWHERE {left} {pair[0]} {right}"
