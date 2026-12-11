"""Generate the derived nodes of a schema graph (M4.02).

One derived node per (foreign key column, aggregate item set): for every
one-column foreign key of every original table whose edge does not go to a
mirror (so self-references like employee.manager_id are left out), each set
of 1 to max_aggs items, chosen from COUNT(DISTINCT pk) and one AGG slot per
measure column. Fan-out does not apply: a summary reads one table. A key
column whose foreign keys reach more than one table is skipped (its key's
table would be ambiguous); the rest of the schema is still generated.

Each node is joined to its key's table by a forward and a backward edge
(derived_edges.py). The nodes are added to a copy of the graph; the
original is never changed.
The definitions are listed first and checked against max_derived_nodes, so
a schema that would give too many nodes raises before any node is built.
"""

import copy
from itertools import combinations

from brutal_sql.graph.derived_edges import add_derived_node_edges
from brutal_sql.graph.derived_node import build_derived_node
from brutal_sql.graph.derived_source import DerivedSource
from brutal_sql.graph.entity import ColumnRole, EdgeType, EntityNode
from brutal_sql.graph.errors import GraphError
from brutal_sql.graph.schema_graph import Graph

DEFAULT_MAX_DERIVED_NODES = 200
COUNT_ITEM = ""


def generate_derived_nodes(
    graph: Graph,
    max_aggs: int,
    *,
    max_derived_nodes: int = DEFAULT_MAX_DERIVED_NODES,
) -> Graph:
    """Return a copy of graph with every derived node and its two edges added.

    Nodes are added in a stable order (see derived_node_sources).

    Raises GraphError if max_aggs or max_derived_nodes is not an integer of at
    least 1, or, before any node is built, if there would be more than
    max_derived_nodes derived nodes. graph itself is never changed.
    """
    _require_positive_integer(max_derived_nodes, "max_derived_nodes")
    definitions = derived_node_sources(graph, max_aggs)
    if len(definitions) > max_derived_nodes:
        raise GraphError(
            f"graph {graph.schema_name!r} would get {len(definitions)} derived "
            f"nodes, more than max_derived_nodes={max_derived_nodes}"
        )
    extended = copy.deepcopy(graph)
    for definition in definitions:
        node = _build_node(extended, definition, max_aggs)
        extended.add_node(node)
        add_derived_node_edges(extended, node.name)
    return extended


def derived_node_sources(graph: Graph, max_aggs: int) -> list[DerivedSource]:
    """Return the definition of every derived node of graph; nothing is built.

    Order: source tables by name, then key columns by name, then item sets by
    size; within a size COUNT comes first, then the measures by name. Raises
    GraphError if graph is not a Graph or max_aggs is not an integer of at
    least 1.
    """
    if not isinstance(graph, Graph):
        raise GraphError(f"not a Graph: {graph!r}")
    _require_positive_integer(max_aggs, "max_aggs")
    definitions = []
    for source in sorted(graph.nodes, key=lambda node: node.name):
        if source.is_mirror or source.is_derived:
            continue
        items = _aggregate_items(source)
        for key_column in _key_columns(graph, source):
            definitions.extend(_definitions(source, key_column, items, max_aggs))
    return definitions


def _require_positive_integer(value: object, name: str) -> None:
    """Raise GraphError unless value is an int (not a bool) of at least 1."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise GraphError(f"{name} must be an integer of at least 1, got {value!r}")


def _key_columns(graph: Graph, source: EntityNode) -> list[str]:
    """Return the source's one-column foreign keys with one non-mirror target.

    A column whose foreign keys reach more than one (table, column) target is
    skipped: its key's table would be ambiguous (derived_key_target raises).
    """
    targets: dict[str, set[tuple[str, str]]] = {}
    for edge in source.edges:
        if edge.edge_type is EdgeType.FORWARD and not edge.extra_column_pairs:
            target = (edge.target_table, edge.target_table_field)
            targets.setdefault(edge.source_field, set()).add(target)
    return sorted(
        column
        for column, reached in targets.items()
        if len(reached) == 1 and not graph.get_node(next(iter(reached))[0]).is_mirror
    )


def _aggregate_items(source: EntityNode) -> list[str]:
    """Return COUNT_ITEM (if the source can be counted) then its measures.

    COUNT needs a one-column primary key with role key, as count_items does.
    """
    roles = {attribute.name: attribute.role for attribute in source.attributes}
    key = source.primary_key
    countable = len(key) == 1 and roles[key[0]] is ColumnRole.KEY
    measures = sorted(
        name for name, role in roles.items() if role is ColumnRole.MEASURE
    )
    return [COUNT_ITEM, *measures] if countable else measures


def _definitions(
    source: EntityNode, key_column: str, items: list[str], max_aggs: int
) -> list[DerivedSource]:
    """Return one definition per set of 1 to max_aggs items, by size."""
    definitions = []
    for size in range(1, min(max_aggs, len(items)) + 1):
        for chosen in combinations(items, size):
            count_column = source.primary_key[0] if COUNT_ITEM in chosen else None
            agg_columns = tuple(item for item in chosen if item != COUNT_ITEM)
            definitions.append(
                DerivedSource(source.name, key_column, count_column, agg_columns)
            )
    return definitions


def _build_node(graph: Graph, definition: DerivedSource, max_aggs: int) -> EntityNode:
    """Build the derived node a definition describes, checked against graph."""
    return build_derived_node(
        graph,
        definition.source_table,
        definition.key_column,
        max_aggs=max_aggs,
        count=definition.count_column is not None,
        agg_columns=definition.agg_columns,
    )
