"""Which groups and rows a grouped candidate holds, for its MAX / MIN (ANT-124).

compare_overall compares a COUNT or AGG output of a grouped candidate with
its MAX or MIN over the candidate's own groups. Two things can make that
extreme wrong, and both are read from the candidate's own SQL:

* fan-out: a SUM or AVG over a table whose rows the joins repeat counts a
  row once per repeat (SUM(orders.total_amount) over orders JOIN
  order_items counts an order once per item). It is right only when every
  JOIN, walked from the aggregated table along the key side to the
  referenced side of a foreign key of the graph, is to-one. A LEFT JOIN or
  a NULL key repeats nothing, so both are allowed. A bracketed JOIN group,
  a mirror or derived subquery, or a table joined under another name is
  refused. COUNT(DISTINCT key), MAX and MIN are not changed by repeats;
* missing groups: "the customer with the fewest orders" is the one with 0
  orders, which only a LEFT JOIN keeps. The MAX or MIN of a COUNT is taken
  (compare_grouped.py) only when the counted table is on the nullable side
  of a LEFT JOIN, no GROUP BY table is, and the candidate keeps every row
  of each GROUP BY table (no WHERE or HAVING, every inner join along a
  required key: compare_columns.keeps_every_row).
"""

from brutal_sql.candidates import Candidate
from brutal_sql.graph import EdgeType, Graph
from brutal_sql.runtime.operators.compare_columns import keeps_every_row
from brutal_sql.runtime.operators.group_sizes import group_by_items
from brutal_sql.runtime.operators.ratio_joins import (
    FROM_LINE,
    JOIN_LINE,
    LATER_CLAUSES,
    own_name,
    unquote,
)
from brutal_sql.runtime.operators.select_items import QUALIFIED, OutputItem
from brutal_sql.runtime.operators.sql_clauses import left_joined_tables

LEFT = "LEFT "
REPEAT_SAFE = ("COUNT(DISTINCT ", "MAX(", "MIN(")
"""Aggregates whose value repeated rows do not change."""


def counts_rows_once(graph: Graph, candidate: Candidate, item: OutputItem) -> bool:
    """Return True if item's aggregate is not changed by repeated rows.

    COUNT(DISTINCT ...), MAX and MIN always are; any other aggregate only
    when the joins never repeat a row of its table (rows_not_repeated).
    """
    if item.expression.startswith(REPEAT_SAFE):
        return True
    return rows_not_repeated(graph, candidate.sql_template, item.column.table)


def rows_not_repeated(graph: Graph, sql: str, table: str) -> bool:
    """Return True if every JOIN of sql is walked to-one from table."""
    lines = [line for line in sql.split("\n")[1:] if not line.startswith(LATER_CLAUSES)]
    start = FROM_LINE.fullmatch(lines[0]) if lines else None
    if start is None or not own_name(start.group(2), start.group(3)):
        return False
    tables, forward = {unquote(start.group(3))}, {}
    for line in lines[1:]:
        step = to_one_step(graph, line.removeprefix(LEFT))
        if step is None:
            return False
        joined, source, target = step
        tables.add(joined)
        forward.setdefault(source, []).append(target)
    reached, waiting = {table}, [table]
    while waiting:
        for target in forward.get(waiting.pop(), ()):
            if target not in reached:
                reached.add(target)
                waiting.append(target)
    return reached >= tables


def to_one_step(graph: Graph, line: str) -> tuple[str, str, str] | None:
    """Return (joined table, key side, referenced side) of one JOIN line, or
    None when its ON is not one foreign key of the graph (NULLs allowed)."""
    match = JOIN_LINE.fullmatch(line)
    if match is None or not own_name(match.group(2), match.group(3)):
        return None
    joined = unquote(match.group(3))
    left = (unquote(match.group(4)), unquote(match.group(5)))
    right = (unquote(match.group(6)), unquote(match.group(7)))
    if joined not in (left[0], right[0]):
        return None
    for key_side, referenced in ((left, right), (right, left)):
        if is_forward_key(graph, key_side, referenced):
            return joined, key_side[0], referenced[0]
    return None


def is_forward_key(
    graph: Graph, key_side: tuple[str, str], referenced: tuple[str, str]
) -> bool:
    """Return True if key_side's column is a one-column foreign key to
    referenced's column, NULL allowed."""
    node = next((node for node in graph.nodes if node.name == key_side[0]), None)
    return node is not None and any(
        edge.edge_type is EdgeType.FORWARD
        and not edge.extra_column_pairs
        and edge.source_field == key_side[1]
        and edge.target_table == referenced[0]
        and edge.target_table_field == referenced[1]
        for edge in node.edges
    )


def keeps_empty_groups(graph: Graph, candidate: Candidate, item: OutputItem) -> bool:
    """Return True if a group with no counted row is still in the candidate.

    item's table must be LEFT JOINed, and each GROUP BY table must not be:
    every row of it is kept. A GROUP BY item that is not one table's column
    gives False.
    """
    sql = candidate.sql_template
    nullable = left_joined_tables(sql)
    found = [QUALIFIED.fullmatch(group) for group in group_by_items(sql)]
    tables = {unquote(match.group(1)) for match in found if match is not None}
    if item.column.table not in nullable or not found:
        return False
    if any(match is None for match in found) or tables & nullable:
        return False
    return all(keeps_every_row(graph, candidate, table) for table in tables)
