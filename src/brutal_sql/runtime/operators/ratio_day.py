"""A share "by ... date" groups by the day of a timestamp (ANT-132).

"share of quantity by order date" names orders.ordered_at, a timestamp: two
orders on one day at other times are one date, so the share groups by
date_trunc('day', "orders"."ordered_at"), in the SELECT list and the GROUP
BY line:

    SELECT date_trunc('day', "orders"."ordered_at") AS "ordered_at", ...
    GROUP BY date_trunc('day', "orders"."ordered_at")

Only a phrase whose last word is "date" or "dates" asks for the day; "by
ordered at" keeps the exact timestamp. date_trunc keeps the value a
timestamp (midnight of its day in the session's time zone), and the alias
keeps the column name the plain column had. The graph has no SQL types, so
a column of type date comes back as its midnight timestamp: the same groups.
No text of the question reaches the SQL.
"""

import re

from brutal_sql.graph import ColumnRole, Graph
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators.group_sizes import GROUP_BY
from brutal_sql.runtime.operators.ratio_group_words import group_phrase
from brutal_sql.runtime.operators.ratio_sql import replace_select_item
from brutal_sql.runtime.operators.select_items import OutputItem, split_select_items
from brutal_sql.runtime.operators.sql_clauses import SELECT
from brutal_sql.sql.identifiers import quote_identifier

DAY_WORDS = frozenset({"date", "dates"})
"""Last words of a group phrase that ask for the day: "by order date"."""

WORD_BREAK = re.compile(r"[\s_]+")


def groups_by_day(graph: Graph, question: str, group: OutputItem) -> bool:
    """Return True if the phrase of question that groups by the date column
    group ends in "date" or "dates": "by order date", "per order_dates"."""
    if group.role is not ColumnRole.DATE:
        return False
    phrase = group_phrase(graph, question, group)
    if phrase is None:
        return False
    # GROUPED_BY ends right after the name ((?!\w)), so the last word of the
    # match is the last word of the group name, whatever follows it.
    return WORD_BREAK.split(phrase.group(0))[-1].lower() in DAY_WORDS


def day_of(expression: str) -> str:
    """Return the SQL for the day of a date or timestamp expression."""
    return f"date_trunc('day', {expression})"


def group_by_day(sql: str, group: OutputItem) -> str:
    """Return sql with group's column replaced by its day in the SELECT list
    (keeping its column name) and in the GROUP BY line.

    Raises OperatorError unless the column is exactly one item of each.
    """
    first_line = sql.partition("\n")[0]
    select = only_index(split_select_items(first_line.removeprefix(SELECT)), group)
    day = day_of(group.expression)
    sql = replace_select_item(
        sql, select, f"{day} AS {quote_identifier(group.column.column)}"
    )
    lines = sql.split("\n")
    found = [i for i, line in enumerate(lines) if line.startswith(GROUP_BY)]
    if len(found) != 1:
        raise OperatorError("sql must have one GROUP BY line")
    items = split_select_items(lines[found[0]].removeprefix(GROUP_BY))
    items[only_index(items, group)] = day
    lines[found[0]] = GROUP_BY + ", ".join(items)
    return "\n".join(lines)


def only_index(items: list[str], group: OutputItem) -> int:
    """Return the index of the one item that is group's expression.

    Raises OperatorError if there is not exactly one.
    """
    found = [index for index, item in enumerate(items) if item == group.expression]
    if len(found) != 1:
        raise OperatorError("the group column must be exactly one item")
    return found[0]
