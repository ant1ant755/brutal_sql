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
ambiguous and does not count; the copy a mirror node (managers) keeps of
its physical table's column (employee.name) is no second column (ANT-132).
Nothing is guessed: no bare "date".
"""

import re

from brutal_sql.graph import ColumnRole, EntityNode, Graph
from brutal_sql.runtime.operators.group_columns import table_names
from brutal_sql.runtime.operators.ratio_words import (
    GROUPED_BY,
    group_names,
    measure_names,
    name_regex,
    names_any,
    plural,
)
from brutal_sql.runtime.operators.select_items import OutputItem
from brutal_sql.sentences.roles import readable_name

PHRASE_ENDS = frozenset(
    {"and", "or", "in", "for", "with", "where", "of", "on", "at", "from", "to"}
    | {"during", "over"}
)
"""Words that end a group phrase: "by country in UK", "by country of ..."."""

JOINING_MARKS = frozenset("'\u2019-")
"""Marks that join a group phrase to more words ("customer's", "order-date");
any other punctuation ends it."""

CLAUSE_END = re.compile(r"[,;:?!]|\.(?!\d)")
"""Punctuation that ends the clause a group phrase opens."""

NEXT_WORD = re.compile(r"\s*([^\w\s]|\w+)?")


def names_share(
    graph: Graph, question: str, measure: OutputItem, group: OutputItem
) -> bool:
    """Return True if question groups by exactly the group column and names
    the aggregate outside the clause that grouping opens."""
    clause = group_clause(graph, question, group)
    if clause is None:
        return False
    return names_any(outside_clause(question, clause), measure_names(measure))


def group_clause(
    graph: Graph, question: str, group: OutputItem
) -> tuple[int, int] | None:
    """Return the (start, end) of the clause the last phrase grouping by
    exactly the group column opens, or None.

    The phrase is "by", "per", "for each", ... and a whole name of the
    column (see the module docstring); the clause runs from it to the next
    ",", ";", ":", "?", "!" or "." or the end: "by country of the customer"
    in "share of total amount by country of the customer".
    """
    phrase = group_phrase(graph, question, group)
    if phrase is None:
        return None
    start = phrase.start()
    clause_end = CLAUSE_END.search(question, start)
    return start, len(question) if clause_end is None else clause_end.start()


def group_phrase(
    graph: Graph, question: str, group: OutputItem, with_copies: bool = False
) -> re.Match | None:
    """Return the last phrase of question grouping by exactly the group
    column ("by order date"), or None; group_clause starts at it.
    with_copies counts mirror copies as columns (see is_shared)."""
    names = group_phrase_names(graph, group, with_copies)
    phrases = [
        match
        for name in {*names, *(plural(name) for name in names)}
        for match in re.finditer(
            GROUPED_BY.format(name=name_regex(name)), question, re.IGNORECASE
        )
        if ends_phrase(question, match.end())
    ]
    if not phrases:
        return None
    return max(phrases, key=lambda match: (match.start(), match.end()))


def outside_clause(question: str, clause: tuple[int, int]) -> str:
    """Return question without the clause, its two sides kept apart."""
    start, end = clause
    return f"{question[:start]} , {question[end:]}"


def group_phrase_names(
    graph: Graph, group: OutputItem, with_copies: bool = False
) -> tuple[str, ...]:
    """Return every name a question may use for the group column.

    Its own names, less any bare column name another non-key column of the
    graph shares (with_copies: or a mirror copy of one), plus its qualified
    names.
    """
    own = [
        name
        for name in group_names(graph, group)
        if not is_shared(graph, name, group, with_copies)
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
    """Return True if the end of the question, a connective word or a mark
    that joins no words (not "'" or "-") comes after position end."""
    match = NEXT_WORD.match(question, end)
    word = match.group(1) if match else None
    if word is None:
        return True
    if not (word[0].isalnum() or word[0] == "_"):
        return word not in JOINING_MARKS
    return word.lower() in PHRASE_ENDS


def is_shared(
    graph: Graph, name: str, group: OutputItem, with_copies: bool = False
) -> bool:
    """Return True if name is a bare column name of the non-key group column
    and two or more non-key columns of graph go by it. A mirror's copy of a
    column counts only with with_copies (how main counted before ANT-132)."""
    if group.role is ColumnRole.KEY or name.lower() in table_names(group.column.table):
        return False
    owners = [
        attribute
        for node in graph.nodes
        if with_copies or counts_as_owner(node, group)
        for attribute in node.attributes
        if attribute.role is not ColumnRole.KEY
        and name.lower() in attribute_names(attribute.name, attribute.readable_name)
    ]
    return len(owners) > 1


def counts_as_owner(node: EntityNode, group: OutputItem) -> bool:
    """Return False for a mirror node (managers) that is not the group's own
    table: its columns copy its physical table's (employee), which graph
    always holds, so they are no second columns (ANT-132). A group on the
    mirror still counts the physical table: "by name" on managers.name stays
    ambiguous."""
    return node.mirror_of is None or node.name == group.column.table


def attribute_names(name: str, readable: str) -> set[str]:
    """Return the lower-case names a question may use for an attribute."""
    return {readable_name(name).lower(), readable_name(readable).lower()}


def find_node(graph: Graph, table: str) -> EntityNode | None:
    """Return the graph node of table, or None."""
    return next((node for node in graph.nodes if node.name == table), None)


def date_columns(node: EntityNode) -> int:
    """Return how many date columns node has."""
    return sum(attribute.role is ColumnRole.DATE for attribute in node.attributes)
