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
or "in each", as one whole phrase (ratio_group_words.py): "by order date"
names orders.ordered_at, never the orders key. The aggregate must be named
outside the clause that phrase opens: the "customer" of "by country of the
customer" is no count of customers. Nothing is guessed. A phrase ending in
"date" groups a date column by its day (by_day, ratio_day.py). A filter
the share would drop on a bare name the mirror fix opened ("by name in
sales") is refused (ratio_filters.py).
A question that names another table ("percentage of
orders with a complaint by customer") asks for a part of a whole, so it
gets no share. AVG, MIN and MAX have no share. The groups must split the
measure rows exactly once (ratio_joins.py): every table is reached from the
measure table by inner joins along NOT NULL foreign keys, each to-one; no
LEFT JOIN, no mirror or derived subquery. Anything else is refused.
"""

import re
from dataclasses import dataclass

from brutal_sql.candidates import Candidate
from brutal_sql.graph import Graph
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operators.compare_columns import keeps_every_row
from brutal_sql.runtime.operators.group_sizes import group_by_items, is_primary_key
from brutal_sql.runtime.operators.ratio_day import groups_by_day
from brutal_sql.runtime.operators.ratio_filters import drops_mirror_opened_filter
from brutal_sql.runtime.operators.ratio_group_words import names_share
from brutal_sql.runtime.operators.ratio_joins import splits_measure_rows
from brutal_sql.runtime.operators.ratio_words import (
    graph_names,
    named_tables,
    names_another_table,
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
    by_day: bool = False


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
    if not asks_for_share(graph, hint, question, (measure, group)):
        return None
    index = candidate.output_columns.index(measure.name)
    return ShareOfTotal(measure, index, group, groups_by_day(graph, question, group))


def asks_for_share(
    graph: Graph, hint: Hint, question: str, used: tuple[OutputItem, OutputItem]
) -> bool:
    """Return True if question asks for the share of used (aggregate, group)
    only: no other table, no filter dropped on a name the mirror fix opened
    (ratio_filters.py), and the group and aggregate named as
    ratio_group_words.names_share says."""
    return (
        not names_another_table(graph, hint, question, used)
        and not drops_mirror_opened_filter(graph, question, used[1])
        and names_share(graph, question, *used)
    )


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
    """Return True if each row of the aggregate's table is in the candidate
    once and in exactly one group (ratio_joins.splits_measure_rows): only
    inner joins along NOT NULL foreign keys, each to-one away from it."""
    sql = candidate.sql_template
    table = measure.column.table
    if table in left_joined_tables(sql) or group.column.table not in (
        joined_tables(sql)
    ):
        return False
    return splits_measure_rows(graph, sql, table)
