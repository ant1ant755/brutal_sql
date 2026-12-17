"""The SQL pieces of the ratio operator, and when it gives a percentage (M5.11).

Every ratio divides by NULLIF(<denominator>, 0), so a zero denominator
gives NULL instead of an error, and the result is always numeric, never an
integer division (COUNT returns bigint):

    percentage  100.0 * <numerator> / NULLIF(<denominator>, 0)
    fraction    CAST(<numerator> AS numeric) / NULLIF(<denominator>, 0)

The pieces are built from SELECT expressions the candidate already holds and
from quoted graph names, with constant aliases ("percentage", "ratio"), so
no text of the question ever reaches the SQL. No "%" is written either: it
would clash with the driver's parameter markers.

A question asks for a percentage when its ratio hint says so ("percentage",
"percent") or when it holds a "%" sign. The hint rules match whole words
only, so "%" has no rule; percent_hint makes the hint for it.
"""

from types import MappingProxyType

from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators.select_items import split_select_items
from brutal_sql.runtime.operators.sql_clauses import SELECT
from brutal_sql.sql.identifiers import quote_identifier

RATIO = "ratio"
PERCENT_SIGN = "%"
PERCENTAGE_ALIAS, FRACTION_ALIAS = "percentage", "ratio"


def ratio_expression(numerator: str, denominator: str, percent: bool) -> str:
    """Return numerator / denominator as numeric, NULL when denominator is 0.

    percent multiplies by 100. Raises OperatorError if a part is blank or
    percent is not a bool.
    """
    if type(percent) is not bool:
        raise OperatorError("percent must be True or False")
    for part in (numerator, denominator):
        if not isinstance(part, str) or not part.strip():
            raise OperatorError("numerator and denominator must be non-blank")
    guarded = f"NULLIF({denominator}, 0)"
    if percent:
        return f"100.0 * {numerator} / {guarded}"
    return f"CAST({numerator} AS numeric) / {guarded}"


def ratio_alias(percent: bool) -> str:
    """Return the output column name of the ratio: percentage or ratio."""
    return PERCENTAGE_ALIAS if percent else FRACTION_ALIAS


def counted_with_match(count_expression: str, table: str, key_column: str) -> str:
    """Return the COUNT limited to rows with a match in table's LEFT JOIN.

    COUNT(DISTINCT "orders"."id") FILTER (WHERE "complaints"."id" IS NOT NULL)
    """
    column = f"{quote_identifier(table)}.{quote_identifier(key_column)}"
    return f"{count_expression} FILTER (WHERE {column} IS NOT NULL)"


def total_over_groups(aggregate_expression: str) -> str:
    """Return the sum of aggregate_expression over every group of the query."""
    return f"SUM({aggregate_expression}) OVER ()"


def replace_select_item(sql: str, index: int, item: str) -> str:
    """Return sql with the SELECT item at index replaced by item.

    The SELECT list stays on its first line. Raises OperatorError if sql
    does not start with SELECT or index is not one of its items.
    """
    first_line, _, rest = sql.partition("\n")
    if not first_line.startswith(SELECT):
        raise OperatorError("sql must start with a SELECT line")
    items = split_select_items(first_line.removeprefix(SELECT))
    if type(index) is not int or not 0 <= index < len(items):
        raise OperatorError(f"index must name one of {len(items)} SELECT items")
    items[index] = item
    new_first = SELECT + ", ".join(items)
    return f"{new_first}\n{rest}" if rest else new_first


def percent_hint(question: object) -> Hint | None:
    """Return a ratio hint with percent for the first "%" of question, or None.

    "what % of orders got a complaint" has no hint from read_hints, since
    the rules match words only; this gives ratio {percent: True} on "%".
    """
    if not isinstance(question, str) or PERCENT_SIGN not in question:
        return None
    start = question.index(PERCENT_SIGN)
    words = (MatchedWords(PERCENT_SIGN, start, start + 1),)
    parameters = MappingProxyType({"percent": True})
    return Hint(RATIO, parameters, words, "percent_sign")


def wants_percent(hint: Hint, question: str | None) -> bool | None:
    """Return True for a percentage, False for a fraction, None if unclear.

    The hint's "percent" must be a bool (None otherwise); a "%" in the
    question asks for a percentage whatever the hint says.
    """
    percent = hint.parameters.get("percent")
    if type(percent) is not bool:
        return None
    return percent or (question is not None and PERCENT_SIGN in question)
