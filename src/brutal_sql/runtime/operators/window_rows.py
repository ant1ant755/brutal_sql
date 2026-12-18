"""Whether a candidate's rows are exactly one table's rows (M5.12).

A window over the candidate's rows is right only when each row of the row
table is there exactly once and no other row is. The graph alone cannot
tell: "complaints JOIN customer LEFT JOIN orders ON orders.customer_id =
customer.id" holds complaints and orders, and complaints reach orders by a
foreign key of the graph, but this JOIN repeats a complaint for each order
of its customer. So the candidate's own SQL is read, and anything unusual
is refused:

* no line after the joins: no WHERE (a filter, a semi- or anti-join), and
  no GROUP BY, HAVING or ordering;
* the FROM line and every JOIN line are one plain table under its own name
  (no bracketed group, mirror or derived subquery);
* each JOIN's ON is one column pair that is a forward foreign key of the
  graph, so one side meets at most one row of the other. An inner join's
  key must be NOT NULL, so no row is dropped. A LEFT JOIN must go from a
  table already there to the joined table, so it adds no row;
* an inner join never touches a LEFT-joined table: its NULL rows would
  be dropped;
* walking those joins from the row table, always from the key side to the
  referenced side, reaches every table.
"""

from brutal_sql.graph import EdgeType, Graph
from brutal_sql.runtime.operators.ratio_joins import (
    FROM_LINE,
    JOIN_LINE,
    own_name,
    unquote,
)

LEFT = "LEFT "


def rows_are_table_rows(graph: Graph, sql: str, table: str) -> bool:
    """Return True if sql's rows are table's rows, each exactly once."""
    lines = sql.split("\n")[1:]
    start = FROM_LINE.fullmatch(lines[0]) if lines else None
    if start is None or not own_name(start.group(2), start.group(3)):
        return False
    tables, steps, nullable = {unquote(start.group(3))}, [], set()
    for line in lines[1:]:
        step = _join_step(graph, line)
        if step is None:
            return False
        if line.startswith(LEFT):
            nullable.add(step[0])
        elif not nullable.isdisjoint(step[1:]):
            return False
        tables.add(step[0])
        steps.append(step[1:])
    return table in tables and _reached(table, steps) == tables


def _join_step(graph: Graph, line: str) -> tuple[str, str, str] | None:
    """Return (joined table, key side, referenced side) of one JOIN line, or
    None if it is not a to-one join that keeps the rows."""
    is_left = line.startswith(LEFT)
    match = JOIN_LINE.fullmatch(line.removeprefix(LEFT))
    if match is None or not own_name(match.group(2), match.group(3)):
        return None
    table = unquote(match.group(3))
    left = (unquote(match.group(4)), unquote(match.group(5)))
    right = (unquote(match.group(6)), unquote(match.group(7)))
    for key_side, referenced in ((left, right), (right, left)):
        if not _is_forward_key(graph, key_side, referenced, required=not is_left):
            continue
        if not is_left or referenced[0] == table:
            return table, key_side[0], referenced[0]
    return None


def _is_forward_key(
    graph: Graph,
    key_side: tuple[str, str],
    referenced: tuple[str, str],
    required: bool,
) -> bool:
    """Return True if key_side's column is a one-column foreign key to
    referenced's column, NOT NULL when required."""
    node = next((node for node in graph.nodes if node.name == key_side[0]), None)
    return node is not None and any(
        edge.edge_type is EdgeType.FORWARD
        and not (required and edge.nullable)
        and not edge.extra_column_pairs
        and edge.source_field == key_side[1]
        and edge.target_table == referenced[0]
        and edge.target_table_field == referenced[1]
        for edge in node.edges
    )


def _reached(start: str, steps: list[tuple[str, str]]) -> set[str]:
    """Return start and the tables reached from it, key side to referenced."""
    reached, waiting = {start}, [start]
    while waiting:
        source = waiting.pop()
        for key_side, referenced in steps:
            if key_side == source and referenced not in reached:
                reached.add(referenced)
                waiting.append(referenced)
    return reached
