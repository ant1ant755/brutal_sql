"""Recursive SQL for a self-referencing foreign key, any depth (pattern 16).

A mirror table (graph/mirror.py) gives one level of a hierarchy only. A
recursive CTE walks every level. BELOW lists everyone under one row, e.g.
everyone who works under john, at every level:

    WITH RECURSIVE "under_root" ("node_key", "depth") AS (
      SELECT "employee"."id", 1 FROM "s"."employee" AS "employee"
      WHERE "employee"."manager_id" {op1} {value1}
      UNION ALL
      SELECT "employee"."id", "under_root"."depth" + 1
      FROM "s"."employee" AS "employee"
      JOIN "under_root" ON "employee"."manager_id" = "under_root"."node_key"
      WHERE "under_root"."depth" < 20)
    SELECT "employee"."id", "employee"."name" FROM "s"."employee" AS "employee"
    WHERE "employee"."id" IN (SELECT "under_root"."node_key" FROM "under_root")

ABOVE lists the chain of rows above one row (its manager, their manager...).
The starting row itself is not in the result, unless the data has a cycle
through it. The depth column stops the
walk after max_depth levels, so a cycle in bad data can't run forever; the
final IN reads each row once, however often the walk reached it. The value
is left as {op1} {value1} markers for fill_value_slots (bound parameter).
"""

from brutal_sql.graph import MirrorSource, RecursiveDirection
from brutal_sql.sql.identifiers import SqlBuildError, quote_identifier

DEFAULT_MAX_DEPTH = 20
MAX_RECURSION_DEPTH = 100
"""The deepest walk allowed: deep enough for org charts and parts lists, and
small enough that a cycle in the data stops quickly."""
KEY_COLUMN = quote_identifier("node_key")
DEPTH_COLUMN = quote_identifier("depth")


CTE_NAMES = {
    RecursiveDirection.BELOW: "under_root",
    RecursiveDirection.ABOVE: "above_root",
}


def require_max_depth(max_depth: object) -> None:
    """Raise SqlBuildError unless max_depth is an int from 1 to MAX_RECURSION_DEPTH.

    Only a plain int is accepted, never a bool or another int subclass: the
    value is written into the SQL text, and a subclass could format itself
    as anything. The messages name the type or the limits, never the value.
    """
    if type(max_depth) is not int:
        raise SqlBuildError(
            f"max_depth must be a plain int, got a {type(max_depth).__name__}"
        )
    if not 1 <= max_depth <= MAX_RECURSION_DEPTH:
        raise SqlBuildError(
            f"max_depth must be from 1 to {MAX_RECURSION_DEPTH}, so a cycle in "
            "the data stops early"
        )


def recursive_output_columns(source: MirrorSource) -> list[str]:
    """Return the physical columns the query selects: the key first, then the rest.

    These are the mirror's columns read from the physical table, e.g. id, name.
    """
    if not isinstance(source, MirrorSource):
        raise SqlBuildError(f"not a MirrorSource: {source!r}")
    others = [
        column
        for column in dict.fromkeys(source.physical_columns)
        if column != source.referenced_column
    ]
    return [source.referenced_column, *others]


def build_recursive_sql(
    schema: str,
    source: MirrorSource,
    direction: RecursiveDirection,
    max_depth: int = DEFAULT_MAX_DEPTH,
) -> str:
    """Return the recursive query for a self-reference, with {op1} {value1} markers.

    BELOW returns the rows under the row whose key matches {value1}; ABOVE the
    rows above the row whose key matches it. At most max_depth levels are
    walked. Raises SqlBuildError for a blank schema, a source that is not a
    MirrorSource, an unknown direction or a max_depth that is not a plain int
    from 1 to MAX_RECURSION_DEPTH.
    """
    if not isinstance(direction, RecursiveDirection):
        raise SqlBuildError(f"not a RecursiveDirection: {direction!r}")
    require_max_depth(max_depth)
    columns = recursive_output_columns(source)
    table = _Table(schema, source)
    cte = quote_identifier(CTE_NAMES[direction])
    selected = ", ".join(table.column(column) for column in columns)
    return (
        f"WITH RECURSIVE {cte} ({KEY_COLUMN}, {DEPTH_COLUMN}) AS (\n"
        f"{_walk(table, cte, direction, max_depth)}\n)\n"
        f"SELECT {selected}\n{table.from_clause}\n"
        f"WHERE {table.referenced} IN (SELECT {cte}.{KEY_COLUMN} FROM {cte})"
    )


class _Table:
    """The quoted names of the self-referencing table, for one query."""

    def __init__(self, schema: str, source: MirrorSource) -> None:
        if not isinstance(schema, str) or not schema.strip():
            raise SqlBuildError(f"schema must be a non-blank string, got {schema!r}")
        self.alias = quote_identifier(source.physical_table)
        physical = f"{quote_identifier(schema)}.{self.alias}"
        self.from_clause = f"FROM {physical} AS {self.alias}"
        self.referenced = self.column(source.referenced_column)
        self.referencing = self.column(source.referencing_column)

    def column(self, name: str) -> str:
        """Return "table"."column"."""
        return f"{self.alias}.{quote_identifier(name)}"


def _walk(
    table: _Table, cte: str, direction: RecursiveDirection, max_depth: int
) -> str:
    """Return the anchor and recursive SELECTs of the CTE, joined by UNION ALL."""
    if direction is RecursiveDirection.BELOW:
        found, start, link = table.referenced, table.referencing, table.referencing
        not_null = ""
    else:
        found, start, link = table.referencing, table.referenced, table.referenced
        not_null = f" AND {table.referencing} IS NOT NULL"
    anchor = (
        f"SELECT {found}, 1\n{table.from_clause}\n"
        f"WHERE {start} {{op1}} {{value1}}{not_null}"
    )
    step = (
        f"SELECT {found}, {cte}.{DEPTH_COLUMN} + 1\n{table.from_clause}\n"
        f"JOIN {cte} ON {link} = {cte}.{KEY_COLUMN}\n"
        f"WHERE {cte}.{DEPTH_COLUMN} < {max_depth}{not_null}"
    )
    return f"{anchor}\nUNION ALL\n{step}"
