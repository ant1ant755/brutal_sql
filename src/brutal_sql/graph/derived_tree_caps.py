"""Caps on the derived nodes a join tree may hold (M4.04).

Join trees are generated over the extended graph (generate_derived_nodes)
with the same max_tables; derived nodes count toward it. To keep the count
small, a table set is kept only when:

1. it holds at most max_derived_per_tree derived nodes (default 2);
2. no two of its derived nodes summarise the same source table (two
   summaries of orders on one tree say nothing new);
3. it is not a derived node on its own: a derived node is a leaf joined to
   its key's table, and a lone summary repeats an aggregation shape of its
   source grouped by the key.

Derived nodes are leaves by construction: each has exactly one edge, to its
key's table (derived_edges.py), so it never sits in the middle of a tree.
All the caps depend only on the table set, so they are checked before any
spanning tree is built. With max_derived_per_tree=0 the trees are exactly
those of the graph without derived nodes.
"""

from collections.abc import Sequence

from brutal_sql.graph.entity import EntityNode
from brutal_sql.graph.errors import GraphError
from brutal_sql.graph.join_tree import JoinTree
from brutal_sql.graph.schema_graph import Graph

DEFAULT_MAX_DERIVED_PER_TREE = 2


def require_max_derived_per_tree(value: object) -> None:
    """Raise GraphError unless value is an int (not a bool) of at least 0."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise GraphError(
            f"max_derived_per_tree must be an integer of at least 0, got {value!r}"
        )


def derived_nodes_in(graph: Graph, tables: Sequence[str]) -> list[EntityNode]:
    """Return the derived nodes among tables, in the order given.

    Raises NodeNotFoundError for a table not in graph.
    """
    nodes = [graph.get_node(table) for table in tables]
    return [node for node in nodes if node.is_derived]


def is_within_derived_caps(
    graph: Graph, tables: Sequence[str], max_derived_per_tree: int
) -> bool:
    """True when the table set keeps every derived node cap (module docstring).

    Raises GraphError for an invalid max_derived_per_tree and
    NodeNotFoundError for a table not in graph.
    """
    require_max_derived_per_tree(max_derived_per_tree)
    derived = derived_nodes_in(graph, tables)
    if not derived:
        return True
    sources = {node.derived_from.source_table for node in derived}
    return (
        len(derived) <= max_derived_per_tree
        and len(sources) == len(derived)
        and len(derived) < len(tables)
    )


def has_derived_node(graph: Graph, tree: JoinTree) -> bool:
    """True when the join tree holds at least one derived node."""
    return bool(derived_nodes_in(graph, tree.tables))
