"""Whether a question names exactly the group column of a share (ANT-131).

"share of quantity by order date" must group by orders.ordered_at, never by
orders.id: the words after "by" ("order date") are read as one phrase, and
the phrase must be a whole name of the group column, singular or plural.
It ends at the end of the question, at punctuation or at a connective word
("by country in UK", "by customer, ..."). Any other word after a shorter
name ("by order date" for the orders key, "by customer country" for the
customer key) means the question names something else, so it is refused.

A group column is named by its own names (ratio_words.group_names), by
"<table> <column>" ("customer name", "product title") and, for the only
date column of its table, by "<table> date" ("order date"). A bare column
name that two or more non-key columns of the graph share ("name") is
ambiguous and does not count. Nothing is guessed: no bare "date".
"""

import re

from brutal_sql.graph import ColumnRole, EntityNode, Graph
from brutal_sql.runtime.operators.group_columns import table_names
from brutal_sql.runtime.operators.ratio_words import (
    GROUPED_BY,
    group_names,
    name_regex,
    plural,
)
from brutal_sql.runtime.operators.select_items import OutputItem
from brutal_sql.sentences.roles import readable_name

PHRASE_ENDS = frozenset(
    {"and", "or", "in", "for", "with", "where", "of", "on", "at", "from", "to"}
    | {"during", "over"}
)
"""Words that end a group phrase: "by country in UK", "by country of ..."."""

PHRASE_END_MARKS = frozenset(",.?!;:)")
"""Punctuation that ends a group phrase; "'s" or "-" continues it."""

NEXT_WORD = re.compile(r"\s*([^\w\s]|\w+)?")


def group_phrase_start(graph: Graph, question: str, group: OutputItem) -> int | None:
    """Return where the last phrase that groups by exactly the group column
    starts ("by order date" in "share of quantity by order date"), or None.

    The phrase is "by", "per", "for each", ... and a whole name of the
    column (see the module docstring).
    """
    names = group_phrase_names(graph, group)
    starts = [
        match.start()
        for name in {*names, *(plural(name) for name in names)}
        for match in re.finditer(
            GROUPED_BY.format(name=name_regex(name)), question, re.IGNORECASE
        )
        if ends_phrase(question, match.end())
    ]
    return max(starts, default=None)


def group_phrase_names(graph: Graph, group: OutputItem) -> tuple[str, ...]:
    """Return every name a question may use for the group column.

    Its own names, less any bare column name another non-key column of the
    graph shares, plus its qualified names.
    """
    own = [
        name for name in group_names(graph, group) if not is_shared(graph, name, group)
    ]
    return tuple(dict.fromkeys([*own, *qualified_group_names(graph, group)]))


def qualified_group_names(graph: Graph, group: OutputItem) -> tuple[str, ...]:
    """Return "<table> <column>" names, and "<table> date" for the only date
    column of its table; () for a key column or a table not in graph."""
    node = find_node(graph, group.column.table)
    if node is None or group.role is ColumnRole.KEY:
        return ()
    columns = {readable_name(group.column.column), group.words}
    if group.role is ColumnRole.DATE and date_columns(node) == 1:
        columns.add("date")
    tables = table_names(group.column.table)
    names = {f"{table} {column}" for table in tables for column in columns if column}
    return tuple(sorted(names))


def ends_phrase(question: str, end: int) -> bool:
    """Return True if only closing punctuation, a connective word or the end
    of the question comes after position end."""
    match = NEXT_WORD.match(question, end)
    word = match.group(1) if match else None
    if word is None:
        return True
    return word in PHRASE_END_MARKS or word.lower() in PHRASE_ENDS


def is_shared(graph: Graph, name: str, group: OutputItem) -> bool:
    """Return True if name is a bare column name of the non-key group column
    and two or more non-key columns of graph go by it."""
    if group.role is ColumnRole.KEY or name.lower() in table_names(group.column.table):
        return False
    owners = [
        attribute
        for node in graph.nodes
        for attribute in node.attributes
        if attribute.role is not ColumnRole.KEY
        and name.lower() in attribute_names(attribute.name, attribute.readable_name)
    ]
    return len(owners) > 1


def attribute_names(name: str, readable: str) -> set[str]:
    """Return the lower-case names a question may use for an attribute."""
    return {readable_name(name).lower(), readable_name(readable).lower()}


def find_node(graph: Graph, table: str) -> EntityNode | None:
    """Return the graph node of table, or None."""
    return next((node for node in graph.nodes if node.name == table), None)


def date_columns(node: EntityNode) -> int:
    """Return how many date columns node has."""
    return sum(attribute.role is ColumnRole.DATE for attribute in node.attributes)
