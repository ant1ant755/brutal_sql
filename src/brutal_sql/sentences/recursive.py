"""Sentences for the recursive templates of a self-referencing foreign key.

Each mirror node (e.g. managers, a copy of employee) gets two recursive
templates (sql/recursive_sql.py), each read with a blank for the starting
row:

    BELOW  employee reports to managers, at any level, under ___.
    ABOVE  managers above employee ___, at any level.

The verb is the annotated forward verb of the edge from the table to its
mirror. Both directions need it annotated: a placeholder verb
("references") raises, as for join trees, even though only BELOW reads it.
"""

from brutal_sql.graph import (
    PLACEHOLDER_VERBS,
    Edge,
    EdgeType,
    EntityNode,
    Graph,
    NodeNotFoundError,
    RecursiveDirection,
)
from brutal_sql.sentences.derived import BLANK
from brutal_sql.sentences.errors import SkeletonSentenceError
from brutal_sql.sentences.roles import readable_name

AT_ANY_LEVEL = "at any level"


def recursive_sentence(
    graph: Graph, mirror_name: str, direction: RecursiveDirection
) -> str:
    """Return the sentence of one recursive template of a mirror node.

    recursive_sentence(graph, "managers", RecursiveDirection.BELOW) gives
    "employee reports to managers, at any level, under ___." Raises
    SkeletonSentenceError if graph is not a Graph, mirror_name is not a
    mirror node of it, direction is not a RecursiveDirection, or the edge to
    the mirror is missing or has only a placeholder verb.
    """
    if not isinstance(direction, RecursiveDirection):
        raise SkeletonSentenceError(f"not a RecursiveDirection: {direction!r}")
    mirror = mirror_node(graph, mirror_name)
    table = readable_name(mirror.mirror_of.physical_table)
    mirror_words = readable_name(mirror.name)
    verb = mirror_verb(graph, mirror)
    if direction is RecursiveDirection.ABOVE:
        return f"{mirror_words} above {table} {BLANK}, {AT_ANY_LEVEL}."
    return f"{table} {verb} {mirror_words}, {AT_ANY_LEVEL}, under {BLANK}."


def mirror_node(graph: Graph, mirror_name: str) -> EntityNode:
    """Return the mirror node named mirror_name.

    Raises SkeletonSentenceError if graph is not a Graph or has no mirror
    node of that name.
    """
    if not isinstance(graph, Graph):
        raise SkeletonSentenceError(f"not a Graph: {graph!r}")
    try:
        node = graph.get_node(mirror_name)
    except NodeNotFoundError as error:
        raise SkeletonSentenceError(f"no mirror node {mirror_name!r}") from error
    if not node.is_mirror:
        raise SkeletonSentenceError(f"{mirror_name!r} is not a mirror node")
    return node


def mirror_edge(graph: Graph, mirror: EntityNode) -> Edge:
    """Return the forward edge from the mirror's physical table to the mirror.

    Raises SkeletonSentenceError if the graph has no such edge.
    """
    physical = mirror.mirror_of.physical_table
    try:
        edges = graph.get_node(physical).edges
    except NodeNotFoundError as error:
        raise SkeletonSentenceError(
            f"no table {physical!r} for {mirror.name!r}"
        ) from error
    for edge in edges:
        if edge.target_table == mirror.name and edge.edge_type is EdgeType.FORWARD:
            return edge
    raise SkeletonSentenceError(f"no edge from {physical!r} to {mirror.name!r}")


def mirror_verb(graph: Graph, mirror: EntityNode) -> str:
    """Return the annotated verb of the edge to the mirror.

    Raises SkeletonSentenceError if that verb is still a placeholder.
    """
    edge = mirror_edge(graph, mirror)
    if edge.verb_label.strip() in PLACEHOLDER_VERBS:
        raise SkeletonSentenceError(
            f"edge {edge.edge_id!r} to {mirror.name!r} has no verb, only the "
            f"placeholder {edge.verb_label!r}; annotate it first"
        )
    return edge.verb_label
