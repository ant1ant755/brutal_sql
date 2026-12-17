"""Whether a share's groups split the measure rows exactly once (M5.11).

A share per group is right only when every row of the measure table (the
table whose rows are counted or summed) is in the candidate exactly once,
and falls in exactly one group. That is checked on the candidate's own SQL,
not on the graph alone, and anything unusual is refused:

* the FROM line and every JOIN line are one plain table each, written
  FROM / JOIN "schema"."t" AS "t" (no LEFT JOIN, no bracketed group, no
  mirror or derived subquery, no table joined under another name);
* each JOIN's ON is one column pair that is a forward foreign key of the
  graph (from the table holding the key to the table it references), with
  no NULL allowed in the key column;
* walking those joins from the measure table, always from the key side to
  the referenced side, reaches every table of the candidate.

Then each measure row meets exactly one row of every other table: none is
dropped (the key is NOT NULL and references an existing row) and none is
repeated (each step is to-one). So the group column, which sits on one of
those tables, puts each measure row in exactly one group.
"""

import re

from brutal_sql.graph import EdgeType, Graph

NAME = r'"((?:[^"]|"")+)"'
FROM_LINE = re.compile(rf"FROM {NAME}\.{NAME} AS {NAME}")
JOIN_LINE = re.compile(
    rf"JOIN {NAME}\.{NAME} AS {NAME} ON {NAME}\.{NAME} = {NAME}\.{NAME}"
)
LATER_CLAUSES = ("WHERE ", "GROUP BY ", "HAVING ", "ORDER BY ", "LIMIT ", "FETCH ")


def splits_measure_rows(graph: Graph, sql: str, measure_table: str) -> bool:
    """Return True if every table is reached from measure_table by inner,
    required, to-one joins of the SQL, as the module docstring says."""
    steps = join_steps(graph, sql)
    if steps is None:
        return False
    tables, forward = steps
    reached, waiting = {measure_table}, [measure_table]
    while waiting:
        source = waiting.pop()
        for target in forward.get(source, ()):
            if target not in reached:
                reached.add(target)
                waiting.append(target)
    return measure_table in tables and reached == tables


def join_steps(graph: Graph, sql: str) -> tuple[set[str], dict[str, list[str]]] | None:
    """Return the candidate's tables and its forward to-one join steps.

    None when a FROM or JOIN line is not a plain table under its own name,
    or a JOIN's ON is not a required forward foreign key of the graph.
    """
    lines = [line for line in sql.split("\n")[1:] if not line.startswith(LATER_CLAUSES)]
    if not lines:
        return None
    start = FROM_LINE.fullmatch(lines[0])
    if start is None or not own_name(start.group(2), start.group(3)):
        return None
    tables, forward = {unquote(start.group(3))}, {}
    for line in lines[1:]:
        step = join_step(graph, line)
        if step is None:
            return None
        table, source, target = step
        tables.add(table)
        forward.setdefault(source, []).append(target)
    return tables, forward


def join_step(graph: Graph, line: str) -> tuple[str, str, str] | None:
    """Return (joined table, key side, referenced side) of one JOIN line."""
    match = JOIN_LINE.fullmatch(line)
    if match is None or not own_name(match.group(2), match.group(3)):
        return None
    table = unquote(match.group(3))
    left = (unquote(match.group(4)), unquote(match.group(5)))
    right = (unquote(match.group(6)), unquote(match.group(7)))
    if table not in (left[0], right[0]):
        return None
    for key_side, referenced in ((left, right), (right, left)):
        if is_required_forward_key(graph, key_side, referenced):
            return table, key_side[0], referenced[0]
    return None


def is_required_forward_key(
    graph: Graph, key_side: tuple[str, str], referenced: tuple[str, str]
) -> bool:
    """Return True if key_side's column is a NOT NULL one-column foreign key
    to referenced's column."""
    node = next((node for node in graph.nodes if node.name == key_side[0]), None)
    return node is not None and any(
        edge.edge_type is EdgeType.FORWARD
        and not edge.nullable
        and not edge.extra_column_pairs
        and edge.source_field == key_side[1]
        and edge.target_table == referenced[0]
        and edge.target_table_field == referenced[1]
        for edge in node.edges
    )


def own_name(table: str, alias: str) -> bool:
    """Return True if a table is used under its own name (no second copy)."""
    return unquote(table) == unquote(alias)


def unquote(identifier: str) -> str:
    """Return a quoted identifier's text with doubled quotes made single."""
    return identifier.replace('""', '"')
