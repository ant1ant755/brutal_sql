"""Which ratio a candidate can give, and whether it means anything (M5.11).

Form 1, part of a whole: "percentage of orders that got a complaint" on an
ungrouped count of the whole table with one LEFT JOIN to the part table:

    SELECT COUNT(DISTINCT "orders"."id") AS "count_orders"
    FROM "joins_shop"."orders" AS "orders"
    LEFT JOIN "joins_shop"."complaints" AS "complaints" ON ...

The count must be COUNT(DISTINCT <whole primary key>), and the candidate
must keep every row of the whole (compare_columns.keeps_every_row): another
table is inner-joined only to-one along a NOT NULL key, never to-many (an
order with no items would be lost). The LEFT JOIN's ON must link the part
to the whole itself, not to a third table (complaints of the order's
customer are not the order's complaints). The first two graph tables the
question names after the hint must be the whole, then the part (singular or
plural), so the complaints-rooted candidate never answers a question about
orders. A question that asks for one ratio per group ("... by customer")
gets none. An inner, semi or anti join has no rows without a match, so its
ratio would always be 100% or 0%: only a LEFT JOIN counts.

Form 2, share per group: "share of total amount by country" on an
aggregation with one GROUP BY column and one aggregate, a SUM-filled AGG
slot or a COUNT(DISTINCT ...). Both the group column and the aggregate's
column (or, for a count, its table) must be named in the question, the
group right after "by", "per", "across", "each", "for each", "for every"
or "in each"; nothing is guessed.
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
from brutal_sql.graph import Graph
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operators.compare_columns import keeps_every_row
from brutal_sql.runtime.operators.group_sizes import (
    group_by_items,
    is_primary_key,
    reached_to_one,
)
from brutal_sql.runtime.operators.ratio_words import (
    graph_names,
    group_names,
    measure_names,
    named_tables,
    names_another_table,
    names_any,
    says_by,
)
from brutal_sql.runtime.operators.select_items import (
    AGG_ALIAS,
    COUNT_PREFIX,
    QUALIFIED,
    OutputItem,
    output_items,
)
from brutal_sql.runtime.operators.sql_clauses import (
    LEFT_JOIN,
    joined_tables,
    left_joined_tables,
)

QUALIFIED_COLUMN = r'"(?:[^"]|"")+"\."(?:[^"]|"")+"'
COUNT_DISTINCT = re.compile(rf"COUNT\(DISTINCT {QUALIFIED_COLUMN}\)")
SUM_OF_COLUMN = re.compile(rf"SUM\({QUALIFIED_COLUMN}\)")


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
    if len(items) != 1 or not is_whole_count(graph, candidate, items[0], left):
        return None
    (part,) = left
    key = single_key(graph, part)
    whole = items[0].column.table
    if key is None or not joins_part_to_whole(sql, part, whole):
        return None
    if named_tables(graph, hint, question)[:2] != [whole, part]:
        return None
    if says_by(question, graph_names(graph)):
        return None
    return PartOfWhole(items[0], 0, part, key)


def is_whole_count(
    graph: Graph, candidate: Candidate, item: OutputItem, nullable: set[str]
) -> bool:
    """Return True for COUNT(DISTINCT <primary key>) of a table not in
    nullable, whose every row the candidate keeps."""
    return (
        item.is_aggregate
        and item.name.startswith(COUNT_PREFIX)
        and COUNT_DISTINCT.fullmatch(item.expression) is not None
        and is_primary_key(graph, item)
        and item.column.table not in nullable
        and keeps_every_row(graph, candidate, item.column.table)
    )


def joins_part_to_whole(sql: str, part: str, whole: str) -> bool:
    """Return True if the one LEFT JOIN line's ON links part and whole only.

    The ON is the last " ON " of the line, after any mirror subquery.
    """
    lines = [line for line in sql.split("\n") if line.startswith(LEFT_JOIN)]
    if len(lines) != 1 or " ON " not in lines[0]:
        return False
    condition = lines[0].rsplit(" ON ", 1)[1]
    tables = {table.replace('""', '"') for table, _ in QUALIFIED.findall(condition)}
    return tables == {part, whole}


def single_key(graph: Graph, table: str) -> str | None:
    """Return the one primary key column of table's node, or None."""
    node = next((node for node in graph.nodes if node.name == table), None)
    if node is None or len(node.primary_key) != 1:
        return None
    return node.primary_key[0]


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
