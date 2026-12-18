"""Which candidates a UNION can take: one row per root row (M5.13).

A UNION of two candidates is only right when each row of both is one row of
the same root table, so the distinct rows of the union are the root rows
that meet either condition. union_shape reads that from the SQL:

    SELECT "customer"."id", "customer"."name"
    FROM "joins_shop"."customer" AS "customer"
    WHERE EXISTS (SELECT 1 FROM "joins_shop"."orders" AS "orders" WHERE ...)

* the FROM line is the root table itself (not a mirror or derived node),
  the candidate's subject ("/r:customer"), and there are no JOIN lines, so
  no row of the root is repeated;
* every output column is a root column, and the root's whole primary key is
  among them, so the UNION's DISTINCT never merges two root rows;
* the WHERE line holds only [NOT] EXISTS subqueries joined by AND, all of
  one kind, each with no subquery inside it.

Anything else (INNER or LEFT joins, aggregations, open slots, an ORDER BY,
a root with no condition) gives None: the operator then does not apply.
"""

import re
from dataclasses import dataclass

from brutal_sql.candidates import Candidate
from brutal_sql.graph import EntityNode, Graph
from brutal_sql.runtime.operators.select_items import split_select_items
from brutal_sql.runtime.operators.sql_clauses import SELECT, is_plain_select
from brutal_sql.sql.identifiers import quote_identifier

WHERE = "WHERE "
SUBJECT_MARK = "/r:"
QUOTED = r'"((?:[^"]|"")+)"'
FROM_LINE = re.compile(rf"FROM {QUOTED}\.{QUOTED} AS {QUOTED}")
ALIAS = re.compile(rf" AS {QUOTED}")
EXISTS = "EXISTS ("
NOT_EXISTS = "NOT EXISTS ("


@dataclass(frozen=True)
class UnionShape:
    """A candidate whose rows are root rows, kept by EXISTS conditions.

    tables names the graph nodes inside its EXISTS subqueries; negated is
    True when they are all NOT EXISTS (an ANTI edge), False when all EXISTS.
    """

    candidate: Candidate
    root: str
    tables: frozenset[str]
    negated: bool


def union_shape(graph: Graph, candidate: Candidate) -> UnionShape | None:
    """Return the candidate's UnionShape, or None if a UNION cannot take it."""
    if not _is_open_free_plain(candidate):
        return None
    lines = candidate.sql_template.split("\n")
    root = _root_table(graph, candidate, lines)
    if root is None or len(lines) != 3 or not lines[2].startswith(WHERE):
        return None
    if not _selects_root_rows(root, candidate, lines[0]):
        return None
    conditions = _exists_conditions(lines[2].removeprefix(WHERE))
    if conditions is None:
        return None
    kinds = {negated for negated, _ in conditions}
    tables = frozenset(table for _, found in conditions for table in found)
    names = {node.name for node in graph.nodes}
    if len(kinds) != 1 or not tables <= names or root.name in tables:
        return None
    return UnionShape(candidate, root.name, tables, kinds.pop())


def _is_open_free_plain(candidate: Candidate) -> bool:
    """Return True for a plain-select join candidate with no open slot."""
    return (
        not candidate.is_aggregation
        and not candidate.slots
        and not candidate.value_slots
        and is_plain_select(candidate.sql_template)
    )


def _root_table(
    graph: Graph, candidate: Candidate, lines: list[str]
) -> EntityNode | None:
    """Return the root node read from the FROM line, or None if not plain.

    The table and its alias must be the same node, the candidate's subject,
    with a primary key, and neither a mirror nor a derived node.
    """
    found = FROM_LINE.fullmatch(lines[1]) if len(lines) > 1 else None
    if found is None:
        return None
    table, alias = _unquote(found.group(2)), _unquote(found.group(3))
    nodes = {node.name: node for node in graph.nodes}
    node = nodes.get(table)
    if node is None or alias != table:
        return None
    if not candidate.candidate_id.endswith(SUBJECT_MARK + table):
        return None
    plain = node.mirror_of is None and node.derived_from is None
    return node if plain and node.primary_key else None


def _selects_root_rows(root: EntityNode, candidate: Candidate, line: str) -> bool:
    """Return True if every output is a root column and the key is among them."""
    # "table.column": a name with another dot gives a column that is not a
    # root attribute, so it is refused, never misread.
    columns = [name.partition(".") for name in candidate.output_columns]
    attributes = {attribute.name for attribute in root.attributes}
    if any(
        table != root.name or column not in attributes for table, _, column in columns
    ):
        return False
    expected = [
        f"{quote_identifier(root.name)}.{quote_identifier(column)}"
        for _, _, column in columns
    ]
    selected = {column for _, _, column in columns}
    has_key = set(root.primary_key) <= selected
    return has_key and split_select_items(line.removeprefix(SELECT)) == expected


def _exists_conditions(
    where: str,
) -> list[tuple[bool, frozenset[str]]] | None:
    """Return (negated, tables) for each [NOT] EXISTS, or None for others."""
    found = []
    for condition in _split_and(where):
        negated = condition.startswith(NOT_EXISTS)
        if not (negated or condition.startswith(EXISTS)):
            return None
        body = condition.removeprefix("NOT ").removeprefix("EXISTS ")
        if not _is_one_bracket(body) or body.count(SELECT) != 1:
            return None
        aliases = frozenset(_unquote(name) for name in ALIAS.findall(body))
        found.append((negated, aliases))
    return found or None


def _split_and(text: str) -> list[str]:
    """Return text split at " AND " outside brackets and quoted names."""
    parts, depth, quoted, start = [], 0, False, 0
    for index, character in enumerate(text):
        if character == '"':
            quoted = not quoted
        elif not quoted and character in "()":
            depth += 1 if character == "(" else -1
        elif not quoted and depth == 0 and text.startswith(" AND ", index):
            parts.append(text[start:index])
            start = index + len(" AND ")
    parts.append(text[start:])
    return [part.strip() for part in parts]


def _is_one_bracket(text: str) -> bool:
    """Return True if text is "(...)" with its first bracket closed last."""
    if not (text.startswith("(") and text.endswith(")")):
        return False
    depth, quoted = 0, False
    for index, character in enumerate(text):
        if character == '"':
            quoted = not quoted
        elif not quoted and character in "()":
            depth += 1 if character == "(" else -1
            if depth == 0 and index != len(text) - 1:
                return False
    return depth == 0


def _unquote(identifier: str) -> str:
    """Return a quoted identifier's text with doubled quotes made single."""
    return identifier.replace('""', '"')
