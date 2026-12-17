"""Which ratio a candidate can give, and whether it means anything (M5.11).

Form 1, part of a whole: "percentage of orders that got a complaint" on an
ungrouped count of the whole table with one LEFT JOIN to the part table:

    SELECT COUNT(DISTINCT "orders"."id") AS "count_orders"
    FROM "joins_shop"."orders" AS "orders"
    LEFT JOIN "joins_shop"."complaints" AS "complaints" ON ...

The count must be COUNT(DISTINCT <whole primary key>), with the whole table
not on the nullable side. The first two graph tables the question names
after the hint must be the whole, then the part (singular or plural), so the
complaints-rooted candidate never answers a question about orders. A
question that asks for one ratio per group ("... by customer") gets none:
the ungrouped ratio would not answer it. An inner,
semi or anti join has no rows without a match, so its ratio would always be
100% or 0%: only a LEFT JOIN counts.

Form 2, share per group: "share of total amount by country" on an
aggregation with one GROUP BY column and one aggregate, a SUM-filled AGG
slot or a COUNT(DISTINCT ...). Both the group column and the aggregate's
column (or, for a count, its table) must be named in the question, the
group right after "by", "per", "across" or "for each"; nothing is guessed.
A question that names another table ("percentage of
orders with a complaint by customer") asks for a part of a whole, so it
gets no share. AVG, MIN and MAX have no share. The groups must split the rows
the aggregate reads: the candidate keeps every row of the aggregate's table
(compare_columns.keeps_every_row), the group column's table is reached
from it to-one, and for a SUM every joined table is, so no measure row is
added twice.
"""

import re
from dataclasses import dataclass

from brutal_sql.candidates import Candidate
from brutal_sql.graph import ColumnRole, Graph
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operators.compare_columns import keeps_every_row
from brutal_sql.runtime.operators.group_columns import table_names
from brutal_sql.runtime.operators.group_sizes import (
    group_by_items,
    is_primary_key,
    reached_to_one,
)
from brutal_sql.runtime.operators.partition_columns import KEY_SUFFIX
from brutal_sql.runtime.operators.select_items import (
    AGG_ALIAS,
    COUNT_PREFIX,
    OutputItem,
    output_items,
)
from brutal_sql.runtime.operators.sql_clauses import joined_tables, left_joined_tables
from brutal_sql.runtime.operators.where_columns import mention_names, mention_spans
from brutal_sql.sentences.roles import readable_name

QUALIFIED_COLUMN = r'"(?:[^"]|"")+"\."(?:[^"]|"")+"'
COUNT_DISTINCT = re.compile(rf"COUNT\(DISTINCT {QUALIFIED_COLUMN}\)")
SUM_OF_COLUMN = re.compile(rf"SUM\({QUALIFIED_COLUMN}\)")
GROUPED_BY = (
    r"(?<!\w)(?:by|per|across|for each|for every|in each|each)\s+"
    r"(?:the\s+)?{name}(?!\w)"
)
"""Words that ask for one row per group, then the group's name."""


@dataclass(frozen=True)
class PartOfWhole:
    """Form 1: count the whole's rows that have a row in the part table."""

    count: OutputItem
    index: int
    part_table: str
    part_key: str


@dataclass(frozen=True)
class ShareOfTotal:
    """Form 2: each group's aggregate over the total of all groups."""

    measure: OutputItem
    index: int
    group: OutputItem


def choose_part_of_whole(
    graph: Graph, candidate: Candidate, hint: Hint, question: str
) -> PartOfWhole | None:
    """Return form 1 for the candidate, or None if it does not fit."""
    sql = candidate.sql_template
    left = left_joined_tables(sql)
    items = output_items(graph, candidate)
    if group_by_items(sql) or len(left) != 1 or len(candidate.output_columns) != 1:
        return None
    if len(items) != 1 or not is_whole_count(graph, items[0], left):
        return None
    (part,) = left
    key = single_key(graph, part)
    whole = items[0].column.table
    if key is None or named_tables(graph, hint, question)[:2] != [whole, part]:
        return None
    if says_by(question, graph_names(graph)):
        return None
    return PartOfWhole(items[0], 0, part, key)


def graph_names(graph: Graph) -> tuple[str, ...]:
    """Return the words a question may use for any table or column of graph."""
    names = {name for node in graph.nodes for name in table_names(node.name)}
    for node in graph.nodes:
        for attribute in node.attributes:
            names.add(readable_name(attribute.readable_name))
            names.add(readable_name(attribute.name))
    return tuple(sorted(name for name in names if name.strip()))


def is_whole_count(graph: Graph, item: OutputItem, nullable: set[str]) -> bool:
    """Return True for COUNT(DISTINCT <primary key>) of a table not in nullable."""
    return (
        item.is_aggregate
        and item.name.startswith(COUNT_PREFIX)
        and COUNT_DISTINCT.fullmatch(item.expression) is not None
        and is_primary_key(graph, item)
        and item.column.table not in nullable
    )


def single_key(graph: Graph, table: str) -> str | None:
    """Return the one primary key column of table's node, or None."""
    node = next((node for node in graph.nodes if node.name == table), None)
    if node is None or len(node.primary_key) != 1:
        return None
    return node.primary_key[0]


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


def choose_share(
    graph: Graph, candidate: Candidate, hint: Hint, question: str
) -> ShareOfTotal | None:
    """Return form 2 for the candidate, or None if it does not fit."""
    group_by = group_by_items(candidate.sql_template)
    items = output_items(graph, candidate)
    if len(group_by) != 1 or len(items) != len(candidate.output_columns):
        return None
    groups = [item for item in items if not item.is_aggregate]
    aggregates = [item for item in items if item.is_aggregate]
    if len(groups) != 1 or len(aggregates) != 1:
        return None
    group, measure = groups[0], aggregates[0]
    if group.expression != group_by[0] or not is_shareable(measure):
        return None
    if not splits_rows(graph, candidate, measure, group):
        return None
    if names_another_table(graph, hint, question, (measure, group)):
        return None
    if not says_by(question, group_names(graph, group)):
        return None
    if not names_any(question, measure_names(measure)):
        return None
    return ShareOfTotal(measure, candidate.output_columns.index(measure.name), group)


def is_shareable(item: OutputItem) -> bool:
    """Return True for a COUNT(DISTINCT ...) or a SUM-filled AGG slot."""
    if item.name.startswith(COUNT_PREFIX):
        return COUNT_DISTINCT.fullmatch(item.expression) is not None
    return (
        AGG_ALIAS.fullmatch(item.name) is not None
        and SUM_OF_COLUMN.fullmatch(item.expression) is not None
    )


def splits_rows(
    graph: Graph, candidate: Candidate, measure: OutputItem, group: OutputItem
) -> bool:
    """Return True if the groups split the rows the aggregate reads.

    Every row of the aggregate's table is kept, its group column's table is
    reached to-one from it, and for a SUM so is every joined table.
    """
    table = measure.column.table
    if not keeps_every_row(graph, candidate, table):
        return False
    tables = joined_tables(candidate.sql_template)
    is_count = measure.name.startswith(COUNT_PREFIX)
    needed = {group.column.table} if is_count else tables
    return needed <= reached_to_one(graph, table, tables)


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
