"""The per-group value a row is compared with, and its allowlists (M5.10).

Form 1 compares a measure with its group's average, through a window:

    SELECT * FROM (
    SELECT "orders"."id", "orders"."customer_id", "orders"."total_amount",
    AVG("orders"."total_amount") OVER (PARTITION BY "orders"."customer_id")
    AS "group_avg"                                                <- one line
    FROM "joins_shop"."orders" AS "orders"
    WHERE "orders"."customer_id" IS NOT NULL
    ) AS "grouped"
    WHERE "grouped"."total_amount" > "grouped"."group_avg"

Rows whose partition is NULL belong to no group: they are left out, as a
hand-written "g.customer_id = o.customer_id" leaves them out. The hint comes
from read_hints ("above average per customer") or from possessive_group_hint
("above the customer's average"), whose partition word is never SQL.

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

import re
from types import MappingProxyType

from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators.sql_clauses import (
    add_condition,
    has_ordering,
    is_plain_select,
)
from brutal_sql.sql.identifiers import quote_identifier

COMPARE_GROUP = "compare_group"
GROUP_AVERAGE = "AVG"
GROUP_AVERAGE_PAIRS = ((">", GROUP_AVERAGE), ("<", GROUP_AVERAGE))
"""The only (comparison, function) pairs of form 1."""
COLUMN_COMPARISONS = (">", ">=", "<", "<=", "=")
"""The only comparisons of form 2."""
GROUP_COLUMN = "group_avg"
POSSESSIVE_RULE = "possessive_average"
POSSESSIVE_AVERAGE = re.compile(
    r"(?<!\w)(above|below)\s+(?:the|their|that|its)\s+([a-z_]+?)(?:'s|s'|\u2019s)"
    r"\s+average(?!\w)",
    re.IGNORECASE,
)
""""above the customer's average": the comparison and the partition word."""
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
    inner = _with_window(sql, window, partition_expression)
    grouped = quote_identifier(GROUPED)
    left = f"{grouped}.{quote_identifier(name)}"
    right = f"{grouped}.{quote_identifier(GROUP_COLUMN)}"
    return f"SELECT * FROM (\n{inner}\n) AS {grouped}\nWHERE {left} {pair[0]} {right}"


def _with_window(sql: str, window: str, partition_expression: str) -> str:
    """Return sql with window added to its SELECT list and its rows of a NULL
    partition left out: they belong to no group, so they are neither
    averaged with each other nor kept."""
    keyed = add_condition(sql, "WHERE", f"{partition_expression} IS NOT NULL")
    first_line, rest = (keyed.split("\n", 1) + [""])[:2]
    return f"{first_line}, {window}" + (f"\n{rest}" if rest else "")


def possessive_group_hint(question: object) -> Hint | None:
    """Return a form 1 compare_group hint for "above / below the X's average".

    "orders above the customer's average amount" gives comparison ">",
    function AVG and partition "customer", with the matched words; "their",
    "that" and "its" work like "the". The word is only matched against the
    candidate's columns later, never written into SQL. None when the
    question is not a string or has no such phrase.
    """
    if not isinstance(question, str):
        return None
    match = POSSESSIVE_AVERAGE.search(question)
    if match is None:
        return None
    comparison = ">" if match.group(1).lower() == "above" else "<"
    parameters = MappingProxyType(
        {
            "comparison": comparison,
            "function": GROUP_AVERAGE,
            "partition": match.group(2),
        }
    )
    words = (MatchedWords(match.group(0), match.start(), match.end()),)
    return Hint(COMPARE_GROUP, parameters, words, POSSESSIVE_RULE)
