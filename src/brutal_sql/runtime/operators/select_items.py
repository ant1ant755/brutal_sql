"""What each output column of a candidate is, read from its SELECT (M5.05).

An operator that filters, sorts or compares needs more than the output
column names: the SQL expression behind each one, its role and its readable
words. output_items pairs each output column with its SELECT item:

    "orders.total_amount"  "orders"."total_amount"           measure
    "count_orders"         COUNT(DISTINCT "orders"."id")      aggregate
    "agg1"                 {agg1}("orders"."total_amount")    aggregate

A zero-filled COUNT (COALESCE(..., 0) or CASE ... END) and a COUNT(*) of
rows are left out: they have no plain column to filter on. When the SELECT
items cannot be paired with the output columns, there are no items.
"""

import re
from dataclasses import dataclass

from brutal_sql.candidates import Candidate, is_zero_filled
from brutal_sql.graph import ColumnRole, EntityAttribute, Graph, TableColumn
from brutal_sql.runtime.operators.sql_clauses import SELECT, is_plain_select
from brutal_sql.sentences.roles import readable_name

ALIAS = re.compile(r'(.+) AS "((?:[^"]|"")+)"', re.DOTALL)
QUALIFIED = re.compile(r'"((?:[^"]|"")+)"\."((?:[^"]|"")+)"')
AGG_ALIAS = re.compile(r"agg[1-9][0-9]*")
COUNT_PREFIX = "count_"


@dataclass(frozen=True)
class OutputItem:
    """One output column of a candidate, with its SQL expression and words.

    column is the table column the expression reads (for an aggregate, the
    column inside it). is_aggregate is True for a COUNT or AGG alias of an
    aggregation candidate. words is how a sentence names it, e.g. "total
    amount" or "number of orders".
    """

    name: str
    expression: str
    column: TableColumn
    role: ColumnRole | None
    words: str
    is_aggregate: bool = False


def output_items(graph: Graph, candidate: Candidate) -> tuple[OutputItem, ...]:
    """Return the output columns of candidate that an operator can use.

    Returns () for a template that is not a plain SELECT or whose SELECT
    items do not pair with its output columns.
    """
    if not is_plain_select(candidate.sql_template):
        return ()
    first_line = candidate.sql_template.split("\n", 1)[0]
    items = split_select_items(first_line.removeprefix(SELECT))
    if len(items) != len(candidate.output_columns):
        return ()
    attributes = _attributes_by_name(graph)
    found = (
        _output_item(name, item, attributes, candidate.is_aggregation)
        for name, item in zip(candidate.output_columns, items)
        if not is_zero_filled(name)
    )
    return tuple(item for item in found if item is not None)


def split_select_items(select_list: str) -> list[str]:
    """Return the items of a SELECT list, split at commas outside () and "."""
    items, depth, quoted, start = [], 0, False, 0
    for index, character in enumerate(select_list):
        if character == '"':
            quoted = not quoted
        elif not quoted and character in "()":
            depth += 1 if character == "(" else -1
        elif not quoted and depth == 0 and character == ",":
            items.append(select_list[start:index].strip())
            start = index + 1
    items.append(select_list[start:].strip())
    return [item for item in items if item]


def _attributes_by_name(
    graph: Graph,
) -> dict[str, tuple[TableColumn, EntityAttribute]]:
    """Return each "table.column" of the graph with its column and attribute."""
    return {
        str(TableColumn(node.name, attribute.name)): (
            TableColumn(node.name, attribute.name),
            attribute,
        )
        for node in graph.nodes
        for attribute in node.attributes
    }


def _output_item(
    name: str,
    item: str,
    attributes: dict[str, tuple[TableColumn, EntityAttribute]],
    is_aggregation: bool,
) -> OutputItem | None:
    """Return the OutputItem for one output column, or None if not usable."""
    if name in attributes:
        column, attribute = attributes[name]
        words = readable_name(attribute.readable_name)
        return OutputItem(name, item, column, attribute.role, words)
    alias = ALIAS.fullmatch(item)
    if not is_aggregation or alias is None or _unquote(alias.group(2)) != name:
        return None
    return _aggregate_item(name, alias.group(1), attributes)


def _aggregate_item(
    name: str,
    expression: str,
    attributes: dict[str, tuple[TableColumn, EntityAttribute]],
) -> OutputItem | None:
    """Return the item of a COUNT or AGG alias, or None for any other alias."""
    qualified = QUALIFIED.findall(expression)
    if not qualified:
        return None
    column = TableColumn(*(_unquote(part) for part in qualified[-1]))
    if name.startswith(COUNT_PREFIX):
        words = f"number of {readable_name(column.table)}"
    elif AGG_ALIAS.fullmatch(name):
        attribute = attributes.get(str(column))
        readable = attribute[1].readable_name if attribute else column.column
        words = readable_name(readable)
    else:
        return None
    return OutputItem(name, expression, column, ColumnRole.MEASURE, words, True)


def _unquote(identifier: str) -> str:
    """Return a quoted identifier's text with doubled quotes made single."""
    return identifier.replace('""', '"')
