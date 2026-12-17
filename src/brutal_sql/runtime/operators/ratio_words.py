"""Which words of a question name a table, a group or an aggregate (M5.11).

The ratio operator never guesses: a table, a GROUP BY column or an aggregate
counts only when the question names it, as whole words, singular or plural.
A group is named only right after a word that asks for one row per group
("by country", "per customer", "for each customer", "across countries").
The words are matched in the question only; they never reach the SQL.
"""

import re

from brutal_sql.graph import ColumnRole, Graph
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operators.group_columns import table_names
from brutal_sql.runtime.operators.group_sizes import is_primary_key
from brutal_sql.runtime.operators.partition_columns import KEY_SUFFIX
from brutal_sql.runtime.operators.select_items import COUNT_PREFIX, OutputItem
from brutal_sql.runtime.operators.where_columns import mention_names, mention_spans
from brutal_sql.sentences.roles import readable_name

GROUPED_BY = (
    r"(?<!\w)(?:by|per|across|for each|for every|in each|each)\s+"
    r"(?:the\s+)?{name}(?!\w)"
)
"""Words that ask for one row per group, then the group's name."""


def graph_names(graph: Graph) -> tuple[str, ...]:
    """Return the words a question may use for any table or column of graph."""
    names = {name for node in graph.nodes for name in table_names(node.name)}
    for node in graph.nodes:
        for attribute in node.attributes:
            names.add(readable_name(attribute.readable_name))
            names.add(readable_name(attribute.name))
    return tuple(sorted(name for name in names if name.strip()))


def named_tables(graph: Graph, hint: Hint, question: str) -> list[str]:
    """Return the graph tables the question names after the hint, in order.

    Each table is listed once, at its first mention.
    """
    after = hint.words[0].end if hint.words else 0
    found = sorted(
        (start, node.name)
        for node in graph.nodes
        for start, _ in mention_spans(question, table_names(node.name))
        if start >= after
    )
    ordered: list[str] = []
    for _, table in found:
        if table not in ordered:
            ordered.append(table)
    return ordered


def names_another_table(
    graph: Graph, hint: Hint, question: str, used: tuple[OutputItem, ...]
) -> bool:
    """Return True if the question names, after the hint, a graph table that
    neither the aggregate nor the group reads: "percentage of orders with a
    complaint by customer" asks for a part of a whole, not a share."""
    own = {item.column.table for item in used}
    return any(table not in own for table in named_tables(graph, hint, question))


def group_names(graph: Graph, group: OutputItem) -> tuple[str, ...]:
    """Return the words a question may use for the group column.

    Its own names, plus the table a key names: "customer" for customer_id,
    "customer" for customer.id.
    """
    names = list(mention_names(group))
    column = group.column.column
    if group.role is ColumnRole.KEY and column.lower().endswith(KEY_SUFFIX):
        names.extend(table_names(column[: -len(KEY_SUFFIX)]))
    if is_primary_key(graph, group):
        names.extend(table_names(group.column.table))
    return tuple(name for name in names if name.strip())


def measure_names(measure: OutputItem) -> tuple[str, ...]:
    """Return the words a question may use for the aggregate: its column's
    names for a SUM, its table's names for a count."""
    if measure.name.startswith(COUNT_PREFIX):
        return (measure.words, *table_names(measure.column.table))
    return mention_names(measure)


def says_by(question: str, names: tuple[str, ...]) -> bool:
    """Return True if question groups by one of names, singular or plural:
    "by country", "per customer", "for each customer", "across countries"."""
    for name in {*names, *(plural(name) for name in names)}:
        pattern = GROUPED_BY.format(name=_name_regex(name))
        if re.search(pattern, question, re.IGNORECASE):
            return True
    return False


def plural(name: str) -> str:
    """Return name with its last word made plural: "country" -> "countries"."""
    if name.endswith("y") and not name.endswith(("ay", "ey", "oy", "uy")):
        return name[:-1] + "ies"
    return name if name.endswith("s") else name + "s"


def _name_regex(name: str) -> str:
    """Return a regex for a name, its words joined by spaces or "_"."""
    return r"[\s_]+".join(re.escape(part) for part in name.split())


def names_any(question: str, names: tuple[str, ...]) -> bool:
    """Return True if question names any of names as whole words."""
    return bool(mention_spans(question, list(names)))
